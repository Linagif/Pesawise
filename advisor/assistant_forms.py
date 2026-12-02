from django import forms

from core.forms import style_fields


class AssistantQuestionForm(forms.Form):
    question = forms.CharField(
        max_length=500,
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "e.g. Where does most of my money go?",
                                     "autocomplete": "off"}),
    )
    consent = forms.BooleanField(
        required=True,
        label="I agree to send this question and an anonymized summary of my financial data to the site's configured private AI endpoint.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style_fields(self)
