from django.conf import settings
from django.core.paginator import Paginator
from django.db.models import Case, CharField, Exists, F, OuterRef, Value, When
from django.db.models.functions import Cast, Concat

from catalog.kinopoisk import PROVIDER
from catalog.models import ExternalRef, Work
from catalog.presentation import redact

from .services import library_for

TABS = {
    "rated": "Оценённые",
    "recommendations": "Рекомендации",
    "favorite": "Избранное",
    "want_to_watch": "Хочу посмотреть",
    "watched": "Просмотрено",
}
SORTS = {
    "title": "По названию",
    "rating": "По личной оценке",
    "added": "По дате добавления",
}


def list_context(user, query, tabs, default_tab):
    selected = query.get("filter", default_tab)
    if selected not in tabs:
        selected = default_tab
    kind = query.get("kind", "")
    if kind not in Work.Kind.values:
        kind = ""
    sort = query.get("sort", "title")
    if sort not in SORTS:
        sort = "title"

    entries = library_for(user, selected)
    title_field = "work__title"
    kind_field = "work__kind"
    if not settings.KINOPOISK_DATA_APPROVED:
        hidden = Exists(
            ExternalRef.objects.filter(provider=PROVIDER, work_id=OuterRef("work_id"))
        )
        entries = entries.annotate(
            metadata_hidden=hidden,
            list_title=Case(
                When(
                    hidden,
                    then=Concat(Value("Произведение №"), Cast("work_id", CharField())),
                ),
                default=F(title_field),
            ),
            list_kind=Case(
                When(hidden, then=Value(Work.Kind.OTHER)), default=F(kind_field)
            ),
        )
        title_field, kind_field = "list_title", "list_kind"
    if kind:
        entries = entries.filter(**{kind_field: kind})
    orders = {
        "title": (),
        "rating": (F("rating__total").desc(nulls_last=True),),
        "added": (F("added_at").desc(nulls_last=True),),
    }
    page = Paginator(entries.order_by(*orders[sort], title_field, "pk"), 24).get_page(
        query.get("page")
    )
    if not settings.KINOPOISK_DATA_APPROVED:
        for entry in page:
            if entry.metadata_hidden:
                entry.work = redact(entry.work)
    return {
        "page": page,
        "filters": tabs.items(),
        "selected": selected,
        "kinds": Work.Kind.choices,
        "kind": kind,
        "sorts": SORTS.items(),
        "sort": sort,
        "posters_enabled": settings.KINOPOISK_POSTERS_APPROVED,
    }
