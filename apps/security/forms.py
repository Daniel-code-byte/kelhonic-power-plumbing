from django import forms


class CodeForm(forms.Form):
    code = forms.CharField(label="Code from your authenticator app", max_length=20,
                           widget=forms.TextInput(attrs={"class": "form-control form-control-lg", "inputmode": "numeric",
                                                         "autocomplete": "one-time-code", "autofocus": True}))
