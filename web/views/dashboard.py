"""Placeholder dashboard so LOGIN_REDIRECT_URL has a target. Task 10 replaces it."""

from django.http import HttpResponse
from django.views import View

from accounts.mixins import AccountRequiredMixin


class DashboardView(AccountRequiredMixin, View):
    def get(self, request):
        return HttpResponse(f"Dashboard for {request.account.name}", content_type="text/plain")
