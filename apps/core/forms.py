"""Form mixins shared by every public form."""
from django import forms


class HoneypotMixin(forms.Form):
    """
    Invisible field that humans never fill in. Bots that auto-fill every
    input get rejected without a visible CAPTCHA.
    """

    website = forms.CharField(
        required=False,
        label="Leave this field empty",
        widget=forms.TextInput(attrs={"autocomplete": "off", "tabindex": "-1"}),
    )

    def clean_website(self):
        if self.cleaned_data.get("website"):
            raise forms.ValidationError("Spam detected.")
        return ""


class BootstrapFormMixin:
    """Apply Bootstrap 5.3 classes to every widget automatically."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if name == "website":
                continue
            w = field.widget
            if isinstance(w, forms.CheckboxInput):
                w.attrs.setdefault("class", "form-check-input")
            elif isinstance(w, (forms.Select, forms.SelectMultiple)):
                w.attrs.setdefault("class", "form-select")
            elif isinstance(w, forms.RadioSelect):
                w.attrs.setdefault("class", "form-check-input")
            else:
                w.attrs.setdefault("class", "form-control")
            if field.required and not isinstance(w, forms.CheckboxInput):
                w.attrs.setdefault("required", "required")

    def full_clean(self):
        super().full_clean()
        # Mark invalid widgets so Bootstrap styles them and screen readers announce them.
        for name in self.errors:
            if name in self.fields:
                attrs = self.fields[name].widget.attrs
                attrs["class"] = (attrs.get("class", "") + " is-invalid").strip()
                attrs["aria-invalid"] = "true"
                attrs["aria-describedby"] = f"id_{name}_error"


def translate_form(form):
    """Run labels, help text, placeholders and choice labels of a public form
    through the active translation (Kiswahili pages get Kiswahili forms).
    Strings without a translation are shown unchanged."""
    from django.utils.translation import gettext
    for field in form.fields.values():
        if field.label:
            field.label = gettext(str(field.label))
        if field.help_text:
            field.help_text = gettext(str(field.help_text))
        ph = field.widget.attrs.get("placeholder")
        if ph:
            field.widget.attrs["placeholder"] = gettext(ph)
        if hasattr(field, "empty_label") and isinstance(getattr(field, "empty_label", None), str):
            field.empty_label = gettext(field.empty_label)
        choices = getattr(field, "choices", None)
        if choices is not None and not hasattr(field, "queryset"):
            field.choices = [(v, gettext(str(l))) for v, l in choices]
