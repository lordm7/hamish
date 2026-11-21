"""Health check view: lets uptime monitors and CI confirm the app is running."""

from django.http import HttpResponse


def healthz(request):
    return HttpResponse("ok", content_type="text/plain")
