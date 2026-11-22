"""Privacy page, data export and account deletion.

    GET  privacy/                 public policy page (draft, pending legal review)
    GET  settings/data/export/    what the export contains + a download button
    POST settings/data/export/    the ZIP (hamish-export-YYYY-MM-DD.zip)
    GET  settings/data/delete/    confirmation form (type your email and password)
    POST settings/data/delete/    delete everything, log out, back to the landing page

Export and deletion are owner-only (403 for anyone else).
"""

from django import forms
from django.contrib import messages
from django.contrib.auth import logout
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views import View
from django.views.generic import TemplateView

from accounts.mixins import AccountRequiredMixin
from privacy.services import delete_account, export_account
from web.views.settings import owner_only


class PrivacyView(TemplateView):
    template_name = "privacy/privacy.html"


class ExportView(AccountRequiredMixin, View):
    def get(self, request):
        owner_only(request)
        return render(request, "privacy/export_confirm.html")

    def post(self, request):
        owner_only(request)
        data = export_account(request.account)
        response = HttpResponse(data, content_type="application/zip")
        name = f"hamish-export-{timezone.localdate().isoformat()}.zip"
        response["Content-Disposition"] = f'attachment; filename="{name}"'
        return response


class DeleteConfirmForm(forms.Form):
    """The seller proves it is really them: the account email and the password."""

    email = forms.EmailField(label=gettext_lazy("Your account email"))
    password = forms.CharField(label=gettext_lazy("Your password"), widget=forms.PasswordInput)

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean(self):
        cleaned = super().clean()
        email = cleaned.get("email")
        password = cleaned.get("password")
        if email is not None and password is not None:
            if (email.strip().lower() != self.user.email.lower()
                    or not self.user.check_password(password)):
                # One message for both, so it never says which of the two was wrong.
                raise forms.ValidationError(
                    _("The email or password does not match your account."))
        return cleaned


class DeleteView(AccountRequiredMixin, View):
    template_name = "privacy/delete_confirm.html"

    def get(self, request):
        owner_only(request)
        return render(request, self.template_name,
                      {"form": DeleteConfirmForm(user=request.user)})

    def post(self, request):
        owner_only(request)
        form = DeleteConfirmForm(request.POST, user=request.user)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form})
        delete_account(request.account, request.user)
        logout(request)
        messages.success(request, _("Your account and all its data were deleted."))
        return redirect("landing")
