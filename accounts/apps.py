from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = "accounts"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        # Importing the module connects its signal receivers (allauth user_signed_up).
        from . import signals  # noqa: F401
