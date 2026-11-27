from decimal import Decimal

from django import forms
from django.forms import inlineformset_factory

from apps.core.forms import BootstrapFormMixin
from apps.core.models import CurrencyConfiguration

from .models import Material, PurchaseOrder, PurchaseOrderLine, Store, Supplier


class SupplierForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Supplier
        fields = ["name", "contact_person", "phone", "email", "kra_pin", "address", "notes", "is_active"]
        widgets = {"address": forms.Textarea(attrs={"rows": 2}), "notes": forms.Textarea(attrs={"rows": 2})}


class MaterialForm(BootstrapFormMixin, forms.ModelForm):
    opening_store = forms.ModelChoiceField(Store.objects.filter(is_active=True), required=False, label="Opening stock in")
    opening_qty = forms.DecimalField(required=False, min_value=Decimal("0"), label="Opening quantity")

    class Meta:
        model = Material
        fields = ["code", "name", "category", "unit", "currency", "cost_price", "sell_price", "reorder_level", "preferred_supplier", "is_active"]

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["currency"].queryset = CurrencyConfiguration.objects.filter(is_active=True)
        self.fields["preferred_supplier"].queryset = Supplier.objects.filter(is_active=True)
        if self.instance.pk:
            del self.fields["opening_store"], self.fields["opening_qty"]

    def clean(self):
        d = super().clean()
        if d.get("opening_qty") and not d.get("opening_store"):
            self.add_error("opening_store", "Choose where the opening stock is.")
        return d


class OrderForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = PurchaseOrder
        fields = ["supplier", "store", "currency", "expected_on", "notes"]
        widgets = {"expected_on": forms.DateInput(attrs={"type": "date"}), "notes": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["supplier"].queryset = Supplier.objects.filter(is_active=True)
        self.fields["store"].queryset = Store.objects.filter(is_active=True)
        self.fields["currency"].queryset = CurrencyConfiguration.objects.filter(is_active=True)


class OrderLineForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = PurchaseOrderLine
        fields = ["material", "quantity", "unit_cost"]

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["material"].queryset = Material.objects.filter(is_active=True)


OrderLineFormSet = inlineformset_factory(PurchaseOrder, PurchaseOrderLine, form=OrderLineForm, extra=3, can_delete=True, min_num=1,
                                         validate_min=True)


class IssueForm(BootstrapFormMixin, forms.Form):
    material = forms.ModelChoiceField(Material.objects.filter(is_active=True))
    store = forms.ModelChoiceField(Store.objects.filter(is_active=True), label="From store")
    quantity = forms.DecimalField(min_value=Decimal("0.01"), decimal_places=2)


class AdjustForm(BootstrapFormMixin, forms.Form):
    store = forms.ModelChoiceField(Store.objects.filter(is_active=True))
    counted = forms.DecimalField(label="Counted quantity", min_value=Decimal("0"), decimal_places=2)
    reason = forms.CharField(max_length=200, help_text="e.g. monthly count, damaged, found extra")


class TransferForm(BootstrapFormMixin, forms.Form):
    src = forms.ModelChoiceField(Store.objects.filter(is_active=True), label="From")
    dst = forms.ModelChoiceField(Store.objects.filter(is_active=True), label="To")
    quantity = forms.DecimalField(min_value=Decimal("0.01"), decimal_places=2)
