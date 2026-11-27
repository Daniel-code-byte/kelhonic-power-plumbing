from django import forms

from django.utils.translation import gettext as _, gettext_lazy

from apps.core.forms import BootstrapFormMixin, HoneypotMixin, translate_form

from .models import ContactMessage


class ContactForm(BootstrapFormMixin, HoneypotMixin, forms.ModelForm):
    consent = forms.BooleanField(
        required=True, label=gettext_lazy("I agree that my details may be used to respond to this message.")
    )

    class Meta:
        model = ContactMessage
        fields = ["full_name", "email", "phone", "country", "subject", "message"]
        widgets = {"message": forms.Textarea(attrs={"rows": 5})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["country"].choices = [("", "Select country")] + list(self.fields["country"].choices)[1:]
        translate_form(self)

    def clean_message(self):
        msg = self.cleaned_data["message"].strip()
        if len(msg) < 10:
            raise forms.ValidationError(_("Please write a slightly longer message."))
        if msg.lower().count("http") > 3:
            raise forms.ValidationError(_("Too many links in the message."))
        return msg
