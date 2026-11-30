import uuid
from datetime import timedelta
from urllib.parse import urlencode

from django import forms
from django.contrib.auth import login
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.tokens import default_token_generator
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core import signing
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST

from .limits import allowed
from .models import MailIdentity, MailRequest, User

SALT = "accounts.local-mail.v1"


class MailForm(forms.Form):
    mode = forms.ChoiceField(choices=[("register", "Регистрация"), ("reset", "Сброс")])
    email = forms.EmailField(max_length=254)


def return_path(value):
    if value.startswith("/") and url_has_allowed_host_and_scheme(
        value, allowed_hosts=set()
    ):
        return value
    return "/catalog/"


@require_POST
@never_cache
def request_link(request):
    form = MailForm(request.POST)
    if not form.is_valid():
        return HttpResponse(status=422)
    address = form.cleaned_data["email"].casefold()
    mode = form.cleaned_data["mode"]
    with transaction.atomic():
        if allowed(request, "mail", address, mailing=True):
            MailRequest.objects.create(
                email=address,
                mode=mode,
                next_path=return_path(request.POST.get("next", "")),
                origin=request.build_absolute_uri(reverse("account-finish")),
            )
    return HttpResponse(status=202)


@transaction.atomic
def deliver_next_link():
    job = MailRequest.objects.select_for_update(skip_locked=True).order_by("pk").first()
    if job is None:
        return False
    if job.created_at > timezone.now() - timedelta(minutes=15):
        deliver_link(job)
    job.delete()
    return True


def deliver_link(job):
    if job.mode in {"change", "changed", "password"}:
        from .settings_views import deliver_settings_mail

        deliver_settings_mail(job)
        return
    address = job.email
    if job.mode == "register":
        if User.objects.filter(email__iexact=address).exists():
            return
        identity, _ = MailIdentity.objects.get_or_create(email=address)
    else:
        identity = MailIdentity.objects.filter(
            email=address, user__is_active=True, user__email__iexact=address
        ).first()
        if not identity:
            return
    token = signing.dumps(
        {
            "id": str(identity.pk),
            "nonce": str(identity.nonce),
            "purpose": job.mode,
            "next": job.next_path,
            "reset": default_token_generator.make_token(identity.user)
            if job.mode == "reset"
            else "",
        },
        salt=SALT,
    )
    send_mail(
        "Filmoteka · ссылка на 30 минут", job.origin + "#" + token, None, [address]
    )


class RegisterPasswordForm(SetPasswordForm):
    username = forms.CharField(
        label="Логин", max_length=150, validators=[UnicodeUsernameValidator()]
    )

    def clean_username(self):
        value = User.normalize_username(self.cleaned_data["username"])
        if User.objects.filter(username=value).exists():
            raise forms.ValidationError("Выберите другой логин.")
        self.user.username = value
        return value


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def finish(request):
    template = "accounts/finish.html"
    if request.method == "GET":
        return render(request, template)
    token = request.POST.get("token", "")
    invalid = "Срок ссылки истёк или она уже использована."
    try:
        data = signing.loads(token, salt=SALT, max_age=1800)
    except signing.BadSignature:
        return render(request, template, {"error": invalid}, status=400)
    with transaction.atomic():
        identity = (
            MailIdentity.objects.select_for_update().filter(pk=data["id"]).first()
        )
        if not identity or str(identity.nonce) != data["nonce"]:
            return render(request, template, {"error": invalid}, status=400)
        registering = data["purpose"] == "register"
        if registering:
            if (
                identity.user_id
                or User.objects.filter(email__iexact=identity.email).exists()
            ):
                return render(request, template, {"error": invalid}, status=400)
            user = User(email=identity.email)
            form_type = RegisterPasswordForm
        else:
            user = (
                User.objects.select_for_update()
                .filter(
                    pk=identity.user_id, is_active=True, email__iexact=identity.email
                )
                .first()
            )
            if not user or not default_token_generator.check_token(user, data["reset"]):
                return render(request, template, {"error": invalid}, status=400)
            form_type = SetPasswordForm
        form = form_type(
            user, request.POST if "new_password1" in request.POST else None
        )
        if form.is_bound and form.is_valid():
            try:
                with transaction.atomic():
                    user = form.save()
            except IntegrityError:
                if not registering:
                    raise
                form.add_error("username", "Выберите другой логин.")
            else:
                identity.nonce = uuid.uuid4()
                identity.user = user
                identity.save(update_fields=["nonce", "user"])
                if registering:
                    login(request, user)
                    return redirect(data["next"])
                return redirect("/accounts/login/?" + urlencode({"next": data["next"]}))
        return render(
            request,
            template,
            {"form": form, "registering": registering, "token": token},
            status=422 if form.is_bound else 200,
        )
