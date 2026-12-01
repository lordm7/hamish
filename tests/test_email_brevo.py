"""Sending through Brevo's web API (django-anymail), with the network faked.

Production sends email over HTTPS to Brevo because Render's free plan blocks SMTP ports.
This checks the real backend builds the right request: Brevo's address, our key in a
header, the sender and recipient, and a timeout. No email leaves this machine.
"""

from unittest import mock

from django.core.mail import send_mail
from django.test import override_settings

BREVO = {
    "EMAIL_BACKEND": "anymail.backends.brevo.EmailBackend",
    "ANYMAIL": {"BREVO_API_KEY": "xkeysib-test", "REQUESTS_TIMEOUT": 10},
}


def _brevo_ok():
    """A fake HTTP response shaped like Brevo's "accepted" answer."""
    response = mock.Mock(status_code=201)
    response.json.return_value = {"messageId": "<test@smtp-relay.mailin.fr>"}
    response.text = '{"messageId": "<test@smtp-relay.mailin.fr>"}'
    return response


@override_settings(**BREVO)
def test_send_mail_posts_to_the_brevo_api():
    with mock.patch("requests.Session.request", return_value=_brevo_ok()) as request:
        sent = send_mail("Confirm your email", "Click the link", "Hamish <sender@example.com>",
                         ["seller@example.com"])

    assert sent == 1
    # Anymail calls session.request(method=..., url=..., headers=..., data=..., timeout=...).
    kwargs = request.call_args.kwargs
    assert kwargs["method"].upper() == "POST"
    assert kwargs["url"] == "https://api.brevo.com/v3/smtp/email"
    assert kwargs["headers"]["api-key"] == "xkeysib-test"
    assert kwargs["timeout"] == 10
    body = kwargs["data"]
    assert "seller@example.com" in body and "sender@example.com" in body
