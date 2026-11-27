from django import forms
from django.contrib.auth import get_user_model, password_validation
from django.contrib.auth.forms import AuthenticationForm

from apps.accounts.models import Role
from apps.core.forms import BootstrapFormMixin
from apps.core.models import CountryConfiguration

User = get_user_model()


class DashboardLoginForm(BootstrapFormMixin, AuthenticationForm):
    username = forms.CharField(
        label="Username or email",
        widget=forms.TextInput(attrs={"autofocus": True, "autocomplete": "username", "autocapitalize": "none"}),
    )
    password = forms.CharField(
        label="Password", strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "current-password"})
    )
    error_messages = {
        "invalid_login": "The username/email or password is incorrect.",
        "inactive": "This account has been deactivated.",
    }


class StaffUserForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = User
        fields = ["first_name", "last_name", "username", "email", "phone", "role", "country"]

    def __init__(self, *args, acting_user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.acting_user = acting_user
        for f in ("first_name", "last_name", "role"):
            self.fields[f].required = True
        self.fields["role"].queryset = Role.objects.all()
        self.fields["role"].empty_label = "Select role"
        self.fields["country"].queryset = CountryConfiguration.objects.active()
        self.fields["country"].empty_label = "All countries"
        self.fields["country"].help_text = "Primary country of operation."

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        qs = User.objects.filter(email__iexact=email)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError("Another user already uses this email address.")
        return email

    def clean_role(self):
        role = self.cleaned_data["role"]
        # Prevent a Super Admin from demoting themselves and locking everyone out.
        if self.instance.pk and self.instance == self.acting_user and role.code != Role.SUPER_ADMIN \
                and self.instance.role and self.instance.role.code == Role.SUPER_ADMIN and not self.instance.is_superuser:
            raise forms.ValidationError("You cannot remove your own Super Admin role.")
        return role


class StaffUserCreateForm(StaffUserForm):
    password1 = forms.CharField(
        label="Temporary password", strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text="The user must change this password at first sign-in.",
    )
    password2 = forms.CharField(
        label="Confirm temporary password", strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"})
    )

    def clean(self):
        data = super().clean()
        p1, p2 = data.get("password1"), data.get("password2")
        if p1 and p2 and p1 != p2:
            self.add_error("password2", "The two passwords do not match.")
        if p1:
            temp = User(username=data.get("username", ""), email=data.get("email", ""),
                        first_name=data.get("first_name", ""), last_name=data.get("last_name", ""))
            try:
                password_validation.validate_password(p1, temp)
            except forms.ValidationError as e:
                self.add_error("password1", e)
        return data

    def save(self, commit=True):
        user = super().save(commit=False)
        user.user_type = User.UserType.STAFF
        user.set_password(self.cleaned_data["password1"])
        user.must_change_password = True
        if commit:
            user.save()
        return user
