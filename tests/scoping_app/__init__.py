"""Test-only Django app.

It holds tiny AccountOwned models so the tenant-scoping guard can be tested before
the real account-owned models (Product, Listing, ...) exist. It is installed only by
`config/settings_test.py`; production INSTALLED_APPS never contain it.
"""
