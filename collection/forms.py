from django import forms

from .rating import CRITERIA, EMOTIONS


def score_field(label, *, required=False):
    return forms.DecimalField(
        label=label,
        min_value=0,
        max_value=10,
        max_digits=3,
        decimal_places=1,
        required=required,
        widget=forms.NumberInput(attrs={"step": "0.1", "inputmode": "decimal"}),
    )


class RatingForm(forms.Form):
    version = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    impression = score_field("Общее впечатление", required=True)
    emotions = forms.MultipleChoiceField(
        choices=EMOTIONS.items(), required=False, widget=forms.CheckboxSelectMultiple
    )
    comment = forms.CharField(
        label="Комментарий",
        required=False,
        max_length=4000,
        widget=forms.Textarea(attrs={"rows": 3}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, label in CRITERIA.items():
            self.fields[name] = score_field(label)

    @property
    def criteria(self):
        return [self[name] for name in CRITERIA]


class MarkForm(forms.Form):
    mark = forms.ChoiceField(
        choices=(
            ("favorite", "Избранное"),
            ("want_to_watch", "Хочу посмотреть"),
            ("watched", "Просмотрено"),
        )
    )
    value = forms.TypedChoiceField(
        choices=(("true", "Да"), ("false", "Нет")), coerce=lambda value: value == "true"
    )
    version = forms.IntegerField(min_value=1)
