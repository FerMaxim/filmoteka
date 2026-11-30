from django import forms
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.core.paginator import Paginator
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.utils.crypto import salted_hmac
from django.views.decorators.http import require_GET, require_POST
from collection.services import add_to_library, library_for
from collection.views import detail_state
from .models import ExternalRef, Work
from . import provider
from .presentation import present, visible_works
from .kinopoisk import Unavailable
from django.conf import settings


def actor_for(user):
    return salted_hmac("catalog.provider.actor", str(user.pk)).hexdigest()


class SearchForm(forms.Form):
    q = forms.CharField(required=False, max_length=300, label="Название произведения")


class ExternalSearchForm(SearchForm):
    external_page = forms.IntegerField(
        required=False, min_value=1, max_value=20, initial=1
    )


class ImportForm(forms.Form):
    external_id = forms.IntegerField(min_value=1, max_value=15000000)
    q = forms.CharField(max_length=300)
    external_page = forms.IntegerField(min_value=1, max_value=20)


class AddForm(forms.Form):
    added = forms.ChoiceField(choices=[("true", "Добавить")])


@require_GET
def catalog(request):
    authenticated = request.user.is_authenticated
    form = SearchForm(request.GET)
    works = Work.objects.none()
    status = 200
    if form.is_valid():
        works = visible_works(
            Work.objects.filter(title__icontains=form.cleaned_data["q"]),
            authenticated=authenticated,
        )
    else:
        status = 422
    return render(
        request,
        "catalog/list.html",
        {
            "form": form,
            "page": Paginator(works, 24).get_page(request.GET.get("page")),
            "query": form.cleaned_data.get("q", "") if form.is_valid() else "",
            "show_external": request.user.is_authenticated
            or provider.synthetic_guest_enabled(),
            "posters_enabled": settings.KINOPOISK_POSTERS_APPROVED,
        },
        status=status,
    )


@require_GET
def detail(request, pk):
    authenticated = request.user.is_authenticated
    works = Work.objects.all()
    if not authenticated:
        works = visible_works(works, authenticated=False)
    work = get_object_or_404(works, pk=pk)
    personal = detail_state(request.user, work) if authenticated else {}
    entry = personal.get("entry")
    saved = bool(entry and entry.added)
    return render(
        request,
        "catalog/detail.html",
        {
            "work": present(work),
            "saved": saved,
            **personal,
            "posters_enabled": settings.KINOPOISK_POSTERS_APPROVED,
        },
    )


@login_required
@require_GET
def library(request):
    filters = {
        "": "Все",
        "rated": "Оценённые",
        "favorite": "Избранное",
        "want_to_watch": "Хочу посмотреть",
        "watched": "Просмотрено",
    }
    selected = request.GET.get("filter", "")
    if selected not in filters:
        selected = ""
    page = Paginator(library_for(request.user, selected), 24).get_page(
        request.GET.get("page")
    )
    if not settings.KINOPOISK_DATA_APPROVED:
        for entry in page:
            entry.work = present(entry.work)
    return render(
        request,
        "collection/library.html",
        {
            "posters_enabled": settings.KINOPOISK_POSTERS_APPROVED,
            "page": page,
            "filters": filters.items(),
            "selected": selected,
        },
    )


@login_required
@require_POST
def add(request, pk):
    work = get_object_or_404(Work, pk=pk)
    form = AddForm(request.POST)
    if set(request.POST) - {"csrfmiddlewaretoken", "added"} or not form.is_valid():
        return render(
            request,
            "catalog/detail.html",
            {
                "work": present(work),
                "error": "Не удалось добавить произведение. Повторите действие кнопкой ниже.",
            },
            status=422,
        )
    add_to_library(owner=request.user, work=work)
    return HttpResponse(status=303, headers={"Location": "/me/library/"})


@require_GET
def external_search(request):
    authenticated = request.user.is_authenticated
    if not authenticated and not provider.synthetic_guest_enabled():
        return redirect_to_login(request.get_full_path())
    form = ExternalSearchForm(request.GET)
    if not form.is_valid() or not form.cleaned_data["q"]:
        return HttpResponse("Некорректный поисковый запрос.", status=422)
    query = form.cleaned_data["q"]
    page = form.cleaned_data["external_page"] or 1
    if authenticated:
        payload, notice = provider.search(query, page, actor=actor_for(request.user))
        # A local match on any local page must not also appear as an external card.
        local_ids = set(
            ExternalRef.objects.filter(
                provider="kinopoisk_unofficial", work__title__icontains=query
            ).values_list("external_id", flat=True)
        )
        items = [row for row in payload["items"] if row["external_id"] not in local_ids]
    else:
        payload, notice = provider.synthetic_guest_search(query, page)
        items = payload["items"]
    return render(
        request,
        "catalog/external.html",
        {
            "items": items,
            "notice": notice,
            "query": query,
            "external_page": page,
            "next_external_page": page + 1 if page < payload["pages"] else None,
            "posters_enabled": authenticated and settings.KINOPOISK_POSTERS_APPROVED,
        },
    )


@login_required
@require_POST
def import_selected(request):
    form = ImportForm(request.POST)
    if (
        set(request.POST) - {"csrfmiddlewaretoken", "external_id", "q", "external_page"}
        or not form.is_valid()
    ):
        return HttpResponse("Некорректное добавление произведения.", status=422)
    try:
        work = provider.import_work(
            form.cleaned_data["external_id"],
            form.cleaned_data["q"],
            form.cleaned_data["external_page"],
            actor=actor_for(request.user),
        )
    except Unavailable:
        return render(
            request,
            "catalog/import_error.html",
            {"query": form.cleaned_data["q"]},
            status=503,
        )
    add_to_library(owner=request.user, work=work)
    return HttpResponse(status=303, headers={"Location": f"/works/{work.pk}/"})
