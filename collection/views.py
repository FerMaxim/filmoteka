from django import forms
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_POST

from catalog.models import Work

from .forms import MarkForm, RatingForm
from .models import Entry
from .rating import CRITERIA
from .services import VersionConflict, save_rating, set_mark, set_recommendation

MARKS = ("favorite", "want_to_watch", "watched")


def detail_state(user, work):
    entry = (
        Entry.objects.filter(owner=user, work=work)
        .select_related("rating", "recommendation")
        .first()
    )
    rating = getattr(entry, "rating", None)
    initial = {"version": entry.version if entry else 1}
    if rating:
        initial.update(
            {
                name: getattr(rating, name)
                for name in ("impression", *CRITERIA, "comment")
            }
        )
        initial["emotions"] = list(rating.emotions.values_list("pk", flat=True))
    return {
        "entry": entry,
        "rating": rating,
        "recommendation": getattr(entry, "recommendation", None),
        "rating_form": RatingForm(initial=initial),
    }


def submitted_form(request, form_type):
    form = form_type(request.POST)
    if set(request.POST) - set(form.fields) - {"csrfmiddlewaretoken"}:
        return None
    if any(
        len(request.POST.getlist(name)) > 1
        for name in form.fields
        if name != "emotions"
    ):
        return None
    return form


def entry_state(entry):
    marks = {name: getattr(entry, name) for name in MARKS}
    return {
        "version": entry.version,
        "marks": marks,
        "in_library": entry.added
        or any(marks.values())
        or hasattr(entry, "rating")
        or hasattr(entry, "recommendation"),
    }


def conflict_response(owner, work):
    entry = Entry.objects.filter(owner=owner, work=work).first()
    state = entry_state(entry) if entry else {"version": 1}
    return JsonResponse(state, status=409)


@login_required
@require_POST
def mark(request, pk):
    work = get_object_or_404(Work, pk=pk)
    form = submitted_form(request, MarkForm)
    if form is None or not form.is_valid():
        return JsonResponse({"error": "Проверьте параметры отметки."}, status=422)
    try:
        entry = set_mark(owner=request.user, work=work, **form.cleaned_data)
    except VersionConflict:
        return conflict_response(request.user, work)
    return JsonResponse(entry_state(entry))


@login_required
@require_POST
def rate(request, pk):
    work = get_object_or_404(Work, pk=pk)
    form = submitted_form(request, RatingForm)
    if form is None or not form.is_valid():
        return JsonResponse({"error": "Проверьте оценки и комментарий."}, status=422)
    values = form.cleaned_data
    try:
        entry, rating = save_rating(
            owner=request.user,
            work=work,
            version=values["version"],
            scores={name: values[name] for name in ("impression", *CRITERIA)},
            comment=values["comment"],
            emotions=values["emotions"],
        )
    except VersionConflict:
        return conflict_response(request.user, work)
    return JsonResponse({**entry_state(entry), "total": str(rating.total)})


class RecommendationForm(forms.Form):
    version = forms.IntegerField(min_value=1, max_value=2147483647)
    description = forms.CharField(required=False, max_length=1000)
    remove = forms.BooleanField(required=False)


@login_required
@require_POST
def recommend(request, pk):
    work = get_object_or_404(Work, pk=pk)
    form = submitted_form(request, RecommendationForm)
    if form is None or not form.is_valid():
        return HttpResponse("Проверьте описание рекомендации.", status=422)
    values = form.cleaned_data
    try:
        set_recommendation(
            owner=request.user,
            work=work,
            version=values["version"],
            description=None if values["remove"] else values["description"],
        )
    except VersionConflict:
        return HttpResponse("Запись изменилась. Откройте карточку снова.", status=409)
    return HttpResponse(status=303, headers={"Location": f"/works/{work.pk}/"})
