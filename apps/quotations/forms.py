from django import forms


class QuoteSignForm(forms.Form):
    signer_name = forms.CharField(label="Your full name", max_length=120,
                                  widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "name"}))
    signer_title = forms.CharField(label="Your position (optional)", max_length=120, required=False,
                                   help_text="e.g. Bursar, Facilities Manager, Owner",
                                   widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "organization-title"}))
    signer_email = forms.EmailField(label="Email for your signed copy", required=False,
                                    widget=forms.EmailInput(attrs={"class": "form-control", "autocomplete": "email"}))
    signature = forms.CharField(required=False, widget=forms.HiddenInput(attrs={"data-signature-value": ""}))
    agree = forms.BooleanField(label="I accept this quotation, including its payment terms and conditions, "
                                     "and I am authorised to do so.",
                               widget=forms.CheckboxInput(attrs={"class": "form-check-input"}))

    def __init__(self, *args, ask_email=False, **kwargs):
        super().__init__(*args, **kwargs)
        if not ask_email:
            del self.fields["signer_email"]
