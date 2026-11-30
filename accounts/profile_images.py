from dataclasses import dataclass
from io import BytesIO

from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpResponse
from PIL import Image, ImageOps


@dataclass(frozen=True)
class ImageLimits:
    label: str
    input_mib: int
    side: int
    pixels: int
    output_size: tuple[int, int]
    output_bytes: int


LIMITS = {
    "avatar": ImageLimits("Аватар", 5, 4096, 8_000_000, (512, 512), 512_000),
    "background": ImageLimits("Фон", 10, 8192, 20_000_000, (2560, 1440), 2_000_000),
}
MIME_TYPES = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
MIB = 1024 * 1024


class LimitProfileImageRequest:
    """Reject oversized multipart bodies before CSRF processes their fields."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view, args, kwargs):
        if (
            request.method != "POST"
            or request.resolver_match.url_name != "my-profile-image"
        ):
            return None
        limits = LIMITS.get(kwargs["kind"])
        if limits is None:
            return HttpResponse(status=404)
        try:
            length = int(request.META.get("CONTENT_LENGTH", ""))
        except (TypeError, ValueError):
            length = 0
        if length <= 0:
            return HttpResponse("Укажите размер запроса.", status=411)
        # Allow multipart headers and the CSRF field in addition to the file.
        if length > limits.input_mib * MIB + 65536:
            return HttpResponse("Файл слишком большой.", status=413)
        return None


def normalize_image(upload, limits):
    if not 0 < upload.size <= limits.input_mib * MIB:
        raise ValidationError(
            f"Выберите изображение размером до {limits.input_mib} МиБ."
        )
    try:
        with Image.open(upload, formats=tuple(MIME_TYPES)) as image:
            if upload.content_type not in {
                MIME_TYPES[image.format],
                "",
                None,
                "application/octet-stream",
            }:
                raise ValidationError("Формат файла не совпадает с его содержимым.")
            width, height = image.size
            if (
                min(width, height) < 1
                or max(width, height) > limits.side
                or width * height > limits.pixels
            ):
                raise ValidationError(
                    "Уменьшите разрешение изображения и попробуйте снова."
                )
            if getattr(image, "n_frames", 1) != 1 or getattr(
                image, "is_animated", False
            ):
                raise ValidationError("Выберите изображение с одним кадром.")
            image.verify()
        upload.seek(0)
        with Image.open(upload, formats=tuple(MIME_TYPES)) as image:
            photo = ImageOps.exif_transpose(image)
            photo.thumbnail(limits.output_size, Image.Resampling.LANCZOS)
            mode = "RGBA" if photo.has_transparency_data else "RGB"
            with photo.convert(mode) as raster, BytesIO() as output:
                raster.info.clear()
                raster.save(output, format="WEBP", quality=82)
                data = output.getvalue()
    except (OSError, ValueError, SyntaxError, EOFError, Image.DecompressionBombError):
        raise ValidationError(
            "Выберите исправное изображение JPEG, PNG или WebP."
        ) from None
    if len(data) > limits.output_bytes:
        raise ValidationError("Уменьшите разрешение изображения и попробуйте снова.")
    return data


@transaction.atomic
def set_image(user, kind, contents):
    from .models import Profile, ProfileImage

    profile, _ = Profile.objects.select_for_update().get_or_create(user=user)
    if contents is None:
        ProfileImage.objects.filter(profile=profile, kind=kind).delete()
    else:
        ProfileImage.objects.update_or_create(
            profile=profile, kind=kind, defaults={"contents": contents}
        )
