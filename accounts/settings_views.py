import uuid
from datetime import timedelta

from django import forms
from django.conf import settings
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.core import signing
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from .enrollment import delivery_link, link_base
from .limits import allowed
from .models import EmailChange, MailIdentity, MailRequest, User

SALT = "accounts.confirm-email-change.v1"
MAX_AGE = 1800


class EmailChangeForm(forms.Form):
    email = forms.EmailField(label="Новый email", max_length=254)
    password = forms.CharField(
        label="Текущий пароль", widget=forms.PasswordInput, strip=False
    )

    def clean_email(self):
        return self.cleaned_data["email"].casefold()


def password_stamp(user):
    return salted_hmac(SALT, user.password, algorithm="sha256").hexdigest()


def settings_redirect(request, message):
    request.session["account_status"] = message
    return HttpResponse(status=303, headers={"Location": reverse("account-settings")})


def enqueue(address, mode, *, origin="", nonce=None):
    if address and settings.ACCOUNT_MAIL_ENABLED:
        MailRequest.objects.create(
            email=address, mode=mode, origin=origin, change_nonce=nonce
        )


def deliver_settings_mail(job):
    if job.mode == "change":
        if not EmailChange.objects.filter(
            nonce=job.change_nonce, email=job.email, expires_at__gt=timezone.now()
        ).exists():
            return
        token = signing.dumps(str(job.change_nonce), salt=SALT)
        subject = "Filmoteka · подтвердите новый email"
        message = delivery_link(job, "account-email-finish", token)
    elif job.mode == "changed":
        subject = "Filmoteka · email изменён"
        message = "Подтверждённый адрес вашего аккаунта Filmoteka был изменён."
    else:
        subject = "Filmoteka · пароль изменён"
        message = "Пароль вашего аккаунта Filmoteka был изменён."
    return send_mail(subject, message, None, [job.email])


def issue_change(request, user, form):
    if not form.is_valid():
        return False
    address = form.cleaned_data["email"]
    if not user.check_password(form.cleaned_data["password"]):
        form.add_error("password", "Введите текущий пароль.")
    elif (
        user.email.casefold() == address
        or User.objects.filter(email__iexact=address).exclude(pk=user.pk).exists()
        or MailIdentity.objects.filter(email=address, user__isnull=False).exists()
    ):
        form.add_error("email", "Выберите другой адрес.")
    else:
        change, _ = EmailChange.objects.update_or_create(
            user=user,
            defaults={
                "email": address,
                "nonce": uuid.uuid4(),
                "password_stamp": password_stamp(user),
                "expires_at": timezone.now() + timedelta(seconds=MAX_AGE),
            },
        )
        enqueue(
            address,
            "change",
            origin=link_base(request, "account-email-finish"),
            nonce=change.nonce,
        )
        return True
    return False


@never_cache
@sensitive_post_parameters()
@login_required
@require_http_methods(["GET", "POST"])
def account_settings(request):
    password_form = PasswordChangeForm(request.user)
    email_form = EmailChangeForm() if settings.ACCOUNT_MAIL_ENABLED else None
    if request.method == "POST":
        action = request.POST.get("action")
        if action not in {"password", "email"} or (
            action == "email" and email_form is None
        ):
            return HttpResponse(status=422)
        if not allowed(
            request,
            "account-" + action,
            str(request.user.pk),
            mailing=action == "email",
        ):
            return HttpResponse("Попробуйте позже.", status=429)
        with transaction.atomic():
            user = User.objects.select_for_update().get(pk=request.user.pk)
            if action == "email":
                email_form = EmailChangeForm(request.POST)
                if issue_change(request, user, email_form):
                    return settings_redirect(request, "Запрос принят. Проверьте почту.")
            else:
                password_form = PasswordChangeForm(user, request.POST)
                if password_form.is_valid():
                    password_form.save()
                    address = (
                        MailIdentity.objects.filter(user=user)
                        .values_list("email", flat=True)
                        .first()
                    )
                    enqueue(address, "password")
        if action == "password" and password_form.is_valid():
            update_session_auth_hash(request, user)
            return settings_redirect(
                request, "Пароль изменён. Другие сеансы завершены."
            )
    address = (
        MailIdentity.objects.filter(user=request.user)
        .values_list("email", flat=True)
        .first()
    )
    return render(
        request,
        "accounts/settings.html",
        {
            "password_form": password_form,
            "email_form": email_form,
            "address": address,
            "status_message": request.session.pop("account_status", ""),
        },
        status=422 if request.method == "POST" else 200,
    )


@transaction.atomic
def confirm_address(owner, nonce):
    target = (
        EmailChange.objects.filter(user=owner, nonce=nonce)
        .values_list("email", flat=True)
        .first()
    )
    if not target:
        return False
    MailIdentity.objects.get_or_create(email=target)
    identities = list(
        MailIdentity.objects.select_for_update()
        .filter(Q(email=target) | Q(user=owner))
        .order_by("pk")
    )
    user = User.objects.select_for_update().get(pk=owner.pk)
    change = EmailChange.objects.filter(
        user=user, nonce=nonce, expires_at__gt=timezone.now()
    ).first()
    if not change or not constant_time_compare(
        change.password_stamp, password_stamp(user)
    ):
        return False
    destination = next(identity for identity in identities if identity.email == target)
    if (
        destination.user_id
        or User.objects.filter(email__iexact=target).exclude(pk=user.pk).exists()
    ):
        return False
    previous = next(
        (identity for identity in identities if identity.user_id == user.pk), None
    )
    if previous:
        previous.user = None
        previous.nonce = uuid.uuid4()
        previous.save(update_fields=["user", "nonce"])
    destination.user = user
    destination.nonce = uuid.uuid4()
    destination.save(update_fields=["user", "nonce"])
    user.email = target
    user.save(update_fields=["email"])
    change.delete()
    enqueue(previous.email if previous else None, "changed")
    return True


@never_cache
@sensitive_post_parameters()
@login_required
@require_http_methods(["GET", "POST"])
def email_finish(request):
    template = "accounts/email_finish.html"
    if request.method == "GET":
        return render(request, template)
    try:
        nonce = uuid.UUID(
            signing.loads(request.POST.get("token", ""), salt=SALT, max_age=MAX_AGE)
        )
    except (signing.BadSignature, ValueError, TypeError, AttributeError):
        nonce = None
    if nonce and confirm_address(request.user, nonce):
        return settings_redirect(request, "Email изменён.")
    return render(request, template, {"invalid": True}, status=400)
