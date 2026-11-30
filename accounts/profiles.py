from base64 import urlsafe_b64encode

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from catalog.models import Work
from catalog.presentation import visible_works
from collection.browsing import TABS, list_context
from collection.models import Entry

from .models import Profile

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


def identity(profile):
    return {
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
    profile = identity(record)
    share = request.build_absolute_uri(
        reverse("public-profile", args=[request.user.public_id])
    )
    return render(
        request,
        "accounts/profile.html",
        {
            **list_context(request.user, request.GET, PROFILE_TABS, "recommendations"),
            "profile": profile,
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
        if set(request.POST) - set(form.fields) - {"csrfmiddlewaretoken"}:
            return HttpResponse("Проверьте поля профиля.", status=422)
        if form.is_valid():
            Profile.objects.update_or_create(
                user=request.user, defaults=form.cleaned_data
            )
            return redirect_to("my-profile")
    return render(
        request,
        "accounts/profile_edit.html",
        {"form": form},
        status=422 if request.method == "POST" else 200,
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
            "profile": identity(record),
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
