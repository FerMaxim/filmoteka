from base64 import urlsafe_b64encode

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import DatabaseError
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import (
    require_GET,
    require_POST,
    require_http_methods,
    require_safe,
)

from catalog.models import Work
from catalog.presentation import visible_works
from collection.browsing import TABS, list_context
from collection.models import Entry

from .limits import allowed
from .models import Profile, ProfileImage
from .profile_images import LIMITS, normalize_image, set_image

PUBLIC_TABS = {key: TABS[key] for key in ("recommendations", "rated")}
PROFILE_TABS = {**PUBLIC_TABS, **TABS}


class ProfileForm(forms.ModelForm):
    class Meta:
        model = Profile
        fields = ("display_name", "public_enabled")
        labels = {
            "display_name": "Отображаемый ник",
            "public_enabled": "Открыть профиль по ссылке",
        }


def image_urls(profile, *, own=False):
    kinds = ProfileImage.objects.filter(profile_id=profile.pk)
    if not own:
        kinds = kinds.filter(kind=ProfileImage.Kind.AVATAR)
    return {
        kind: reverse("profile-image", args=[profile.user.public_id, kind])
        for kind in kinds.values_list("kind", flat=True)
    }


def identity(profile, avatar=""):
    return {
        **({"avatar": avatar} if avatar else {}),
        "name": profile.display_name or "Профиль",
        "tag": "@"
        + urlsafe_b64encode(profile.user.public_id.bytes).decode().rstrip("="),
    }


def redirect_to(name):
    return HttpResponse(status=303, headers={"Location": reverse(name)})


@never_cache
@login_required
@require_GET
def own_profile(request):
    record = getattr(request.user, "profile", None) or Profile(user=request.user)
    images = image_urls(record, own=True)
    share = request.build_absolute_uri(
        reverse("public-profile", args=[request.user.public_id])
    )
    return render(
        request,
        "accounts/profile.html",
        {
            **list_context(request.user, request.GET, PROFILE_TABS, "recommendations"),
            "profile": identity(record, images.get("avatar", "")),
            "background": images.get("background", ""),
            "share": share if record.public_enabled else "",
        },
    )


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def edit_profile(request):
    record = getattr(request.user, "profile", None) or Profile(user=request.user)
    form = ProfileForm(
        request.POST if request.method == "POST" else None, instance=record
    )
    if request.method == "POST":
        if request.FILES or set(request.POST) - set(form.fields) - {
            "csrfmiddlewaretoken"
        }:
            return HttpResponse("Проверьте поля профиля.", status=422)
        if form.is_valid():
            Profile.objects.update_or_create(
                user=request.user, defaults=form.cleaned_data
            )
            return redirect_to("my-profile")
    return render_profile_edit(
        request, record, form, status=422 if request.method == "POST" else 200
    )


def render_profile_edit(request, record, form, *, kind="", error="", status=200):
    urls = image_urls(record, own=True)
    changed_kind = request.GET.get("image")
    changed_text = {"saved": "Изображение сохранено.", "reset": "Изображение сброшено."}
    return render(
        request,
        "accounts/profile_edit.html",
        {
            "form": form,
            "images": [
                {
                    "kind": key,
                    "label": limits.label,
                    "input_mib": limits.input_mib,
                    "url": urls.get(key),
                    "error": error if key == kind else "",
                    "changed": changed_text.get(request.GET.get("result"))
                    if key == changed_kind
                    else "",
                }
                for key, limits in LIMITS.items()
            ],
        },
        status=status,
    )


@never_cache
@login_required
@require_POST
def change_image(request, kind):
    if kind not in LIMITS:
        raise Http404

    def image_error(message, status=422):
        record = getattr(request.user, "profile", None) or Profile(user=request.user)
        return render_profile_edit(
            request,
            record,
            ProfileForm(instance=record),
            kind=kind,
            error=message,
            status=status,
        )

    files = request.FILES.getlist("image")
    reset = request.POST.getlist("reset")
    valid_action = (reset == ["1"] and not files) or (not reset and len(files) == 1)
    if (
        set(request.POST) - {"csrfmiddlewaretoken", "reset"}
        or set(request.FILES) - {"image"}
        or not valid_action
    ):
        return image_error("Выберите один файл для загрузки или сбросьте изображение.")
    if not allowed(request, "profile-image", str(request.user.pk)):
        return image_error("Слишком много попыток. Повторите через 15 минут.", 429)

    try:
        contents = None if reset else normalize_image(files[0], LIMITS[kind])
        set_image(request.user, kind, contents)
    except ValidationError as error:
        return image_error(error.messages[0])
    except DatabaseError:
        return image_error("Не удалось сохранить изменение. Попробуйте ещё раз.", 503)
    url = reverse("my-profile-edit")
    result = "reset" if reset else "saved"
    return HttpResponse(
        status=303,
        headers={"Location": f"{url}?image={kind}&result={result}#{kind}-heading"},
    )


@never_cache
@require_safe
def profile_image(request, public_id, kind):
    if kind not in LIMITS:
        return HttpResponse(status=404)
    if not request.user.is_authenticated and kind == ProfileImage.Kind.BACKGROUND:
        return HttpResponse(status=404)
    access = Q(profile__user_id=request.user.pk)
    if kind == ProfileImage.Kind.AVATAR:
        access |= Q(profile__public_enabled=True)
    contents = (
        ProfileImage.objects.filter(
            access,
            profile__user__public_id=public_id,
            profile__user__is_active=True,
            kind=kind,
        )
        .values_list("contents", flat=True)
        .first()
    )
    if contents is None:
        return HttpResponse(status=404)
    return HttpResponse(
        bytes(contents),
        content_type="image/webp",
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cross-Origin-Resource-Policy": "same-origin",
        },
    )


@never_cache
@require_GET
def public_profile(request, public_id, tab="recommendations"):
    if tab not in PUBLIC_TABS:
        raise Http404
    record = get_object_or_404(
        Profile.objects.select_related("user"),
        user__public_id=public_id,
        user__is_active=True,
        public_enabled=True,
    )
    work = visible_works(Work.objects.all(), authenticated=False)
    entries = Entry.objects.filter(owner_id=record.pk, work__in=work)
    if tab == "rated":
        entries = entries.filter(rating__isnull=False).values(
            "work__title", "rating__total"
        )
    else:
        entries = entries.filter(recommendation__isnull=False).values(
            "work__title", "recommendation__description"
        )
    return render(
        request,
        "accounts/public_profile.html",
        {
            "profile": identity(record, image_urls(record).get("avatar", "")),
            "tabs": [
                (
                    reverse("public-profile-tab", args=[public_id, key]),
                    label,
                    key == tab,
                )
                for key, label in PUBLIC_TABS.items()
            ],
            "tab": tab,
            "page": Paginator(entries.order_by("work__title", "pk"), 24).get_page(
                request.GET.get("page")
            ),
        },
    )
