from django.conf import settings
from django.http import FileResponse
from accounts import enrollment, profiles, settings_views
from accounts.views import SignInView, SignOutView
from catalog import views as catalog_views
from collection import views as collection_views

from django.db import DatabaseError, connection
from django.http import JsonResponse
from django.urls import path
from django.views.generic import TemplateView
from django.views.decorators.http import require_safe


@require_safe
def live(request):
    return JsonResponse({"status": "ok"})


@require_safe
def ready(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except DatabaseError:
        return JsonResponse({"status": "unavailable"}, status=503)
    return JsonResponse({"status": "ready"})


urlpatterns = [path("health/live", live), path("health/ready", ready)]

urlpatterns += [
    path("", TemplateView.as_view(template_name="home.html")),
]
if settings.SHOW_PROTOTYPE:

    @require_safe
    def prototype_script(request):
        return FileResponse(
            (settings.BASE_DIR / "prototypes" / "app.js").open("rb"),
            content_type="text/javascript",
        )

    urlpatterns += [
        path("prototype/", TemplateView.as_view(template_name="prototype.html")),
        path("prototype/app.js", prototype_script),
    ]


urlpatterns += [
    path("accounts/login/", SignInView.as_view()),
    path("accounts/logout/", SignOutView.as_view()),
    path("me/account/", settings_views.account_settings, name="account-settings"),
    path("catalog/", catalog_views.catalog),
    path("catalog/external/", catalog_views.external_search),
    path("catalog/import/", catalog_views.import_selected),
    path("works/<int:pk>/", catalog_views.detail),
    path("me/library/", catalog_views.library),
    path("me/profile/", profiles.own_profile, name="my-profile"),
    path("me/profile/edit/", profiles.edit_profile, name="my-profile-edit"),
    path(
        "me/profile/images/<str:kind>/", profiles.change_image, name="my-profile-image"
    ),
    path(
        "p/<uuid:public_id>/images/<str:kind>/",
        profiles.profile_image,
        name="profile-image",
    ),
    path("p/<uuid:public_id>/", profiles.public_profile, name="public-profile"),
    path(
        "p/<uuid:public_id>/<str:tab>/",
        profiles.public_profile,
        name="public-profile-tab",
    ),
    path(
        "me/works/<int:pk>/recommendation/",
        collection_views.recommend,
        name="recommend",
    ),
    path("me/works/<int:pk>/library/", catalog_views.add),
]

if settings.ACCOUNT_MAIL_ENABLED:
    urlpatterns += [
        path("accounts/request/", enrollment.request_link, name="account-request"),
        path("accounts/finish/", enrollment.finish, name="account-finish"),
        path(
            "accounts/email/confirm/",
            settings_views.email_finish,
            name="account-email-finish",
        ),
    ]

urlpatterns += [
    path("me/works/<int:pk>/mark/", collection_views.mark),
    path("me/works/<int:pk>/rating/", collection_views.rate),
]
