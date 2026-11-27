from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend


class EmailOrUsernameBackend(ModelBackend):
    """Allow sign-in with either username or email address (case-insensitive email)."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        if username is None or password is None:
            return None
        User = get_user_model()
        lookup = {"email__iexact": username.strip()} if "@" in username else {"username": username.strip()}
        try:
            user = User.objects.select_related("role").get(**lookup)
        except (User.DoesNotExist, User.MultipleObjectsReturned):
            User().set_password(password)  # equalise timing to resist user enumeration
            return None
        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
