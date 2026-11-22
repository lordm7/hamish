import pytest


@pytest.fixture(autouse=True)
def no_first_sync_on_callback(monkeypatch):
    """The OAuth callback starts a first sync; these tests must never reach Salla.
    The sync itself is tested in test_salla_products.py."""
    monkeypatch.setattr("integrations.views.run_first_sync", lambda connection: None)
