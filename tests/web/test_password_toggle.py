"""Show/hide password: app.js adds an eye button to every password field.

The script reads its button labels from <body data-show-password / data-hide-password>,
so these tests check the labels are there and translated, and that the script loads on
the public sign-up and sign-in pages (the JavaScript itself is checked in the browser).
"""

import pytest

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("url", ["/en/accounts/signup/", "/en/accounts/login/"])
def test_auth_pages_carry_the_toggle_labels_and_script(client, url):
    html = client.get(url).content.decode()
    assert 'data-show-password="Show password"' in html
    assert 'data-hide-password="Hide password"' in html
    assert "js/app.js" in html
    assert 'type="password"' in html


def test_toggle_labels_are_translated_in_arabic(client):
    html = client.get("/ar/accounts/signup/").content.decode()
    assert 'data-show-password="إظهار كلمة المرور"' in html
    assert 'data-hide-password="إخفاء كلمة المرور"' in html
