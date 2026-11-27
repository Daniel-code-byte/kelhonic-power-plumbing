from django import forms

from apps.core.forms import BootstrapFormMixin

from .models import EtimsConfig, EtimsItem
from .services import valid_pin


class ConfigForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = EtimsConfig
        fields = ["enabled", "environment", "kra_pin", "branch_id", "device_serial", "default_item_class",
                  "zero_rate_tax_type", "unpaid_payment_type", "credit_note_reason"]
        help_texts = {"kra_pin": "Your company's KRA PIN, e.g. P051234567X"}

    def clean_kra_pin(self):
        pin = (self.cleaned_data.get("kra_pin") or "").strip().upper()
        if pin and not valid_pin(pin):
            raise forms.ValidationError("A KRA PIN is a letter, nine digits and a letter, e.g. P051234567X.")
        return pin

    def clean_branch_id(self):
        b = (self.cleaned_data.get("branch_id") or "00").strip()
        if not (len(b) == 2 and b.isdigit()):
            raise forms.ValidationError("Two digits, e.g. 00 for the head office.")
        return b

    def clean(self):
        d = super().clean()
        if d.get("enabled") and not (d.get("kra_pin") and d.get("device_serial")):
            raise forms.ValidationError("Enter the KRA PIN and device serial before switching eTIMS on.")
        return d


class ItemForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = EtimsItem
        fields = ["name", "key", "keywords", "product_type", "item_class", "pkg_unit", "qty_unit", "is_default", "order"]
        help_texts = {"keywords": "e.g. wiring, socket, breaker — lines containing these words are reported under this item"}
