"""Small changes to allauth's forms (wired in config/settings.py ACCOUNT_FORMS).

Kept apart from web/forms.py so allauth is only imported where it is needed.
"""

from allauth.account.forms import LoginForm as AllauthLoginForm
from django.utils.translation import gettext_lazy as _


class LoginForm(AllauthLoginForm):
    """allauth's sign-in form; only the "Remember me" label changes (allauth says "Remember Me")."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "remember" in self.fields:
            self.fields["remember"].label = _("Remember me")
