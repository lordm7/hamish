"""Tests for the tenant-scoping guard (architecture invariant: no seller reads another's data).

They use the test-only models in tests/scoping_app (Widget, WidgetPart), which are
AccountOwned exactly like the real models added in later tasks.
"""

import asyncio
from pathlib import Path

import pytest
from django.contrib import admin
from django.core import serializers
from django.core.exceptions import ValidationError
from django.db.models import Count, Exists, OuterRef, Q, Subquery
from django.http import Http404
from django.test import RequestFactory

from accounts.admin import AccountOwnedAdmin
from accounts.mixins import get_owned_or_404
from accounts.models import Account, Membership, UnscopedQueryError
from tests.scoping_app.models import Widget, WidgetPart

pytestmark = pytest.mark.django_db

PROJECT_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def widgets(two_accounts):
    a, b = two_accounts
    wa = Widget.objects.create(account=a, name="mine")
    wb = Widget.objects.create(account=b, name="theirs")
    return a, b, wa, wb


# --- The guard fires on every way of reading/writing rows ------------------------------


def test_unscoped_evaluation_raises(widgets):
    with pytest.raises(UnscopedQueryError):
        list(Widget.objects.all())


# Each entry is one way Django can run a query. All must refuse an unscoped queryset.
EVALUATIONS = {
    "iter": lambda qs: [w for w in qs],
    "list": lambda qs: list(qs),
    "len": lambda qs: len(qs),
    "bool": lambda qs: bool(qs),
    "index": lambda qs: qs[0],
    "slice_list": lambda qs: list(qs[:1]),
    "get": lambda qs: qs.get(name="theirs"),
    "count": lambda qs: qs.count(),
    "exists": lambda qs: qs.exists(),
    "aggregate": lambda qs: qs.aggregate(n=Count("id")),
    "update": lambda qs: qs.update(name="hacked"),
    "delete": lambda qs: qs.delete(),
    "first": lambda qs: qs.first(),
    "last": lambda qs: qs.last(),
    "earliest": lambda qs: qs.earliest("id"),
    "latest": lambda qs: qs.latest("id"),
    "in_bulk": lambda qs: qs.in_bulk(),
    "values": lambda qs: list(qs.values("name")),
    "values_list": lambda qs: list(qs.values_list("name", flat=True)),
    "iterator": lambda qs: list(qs.iterator()),
    "aiterator": lambda qs: qs.aiterator(),
    "contains": lambda qs: qs.contains(Widget(pk=1)),
    "get_or_create": lambda qs: qs.get_or_create(name="theirs"),
    "update_or_create": lambda qs: qs.update_or_create(name="theirs"),
    "acount": lambda qs: asyncio.run(qs.acount()),
}


@pytest.mark.parametrize("name", sorted(EVALUATIONS))
def test_every_evaluation_path_is_guarded(widgets, name):
    with pytest.raises(UnscopedQueryError):
        EVALUATIONS[name](Widget.objects.all())


@pytest.mark.parametrize("name", ["update", "delete"])
def test_guarded_writes_change_nothing(widgets, name):
    with pytest.raises(UnscopedQueryError):
        EVALUATIONS[name](Widget.objects.filter(name="theirs"))
    assert Widget.objects.unscoped().filter(name="theirs").count() == 1


# --- Combining querysets (|, &, ^, union, intersection, difference) --------------------------
# Each lambda gets (a, b) = the two accounts and returns a combined queryset.
W = Widget.objects

BAD_COMBINATIONS = {
    # unscoped operand on either side
    "or_unscoped_right": lambda a, b: W.for_account(a) | W.all(),
    "or_unscoped_left": lambda a, b: W.all() | W.for_account(a),
    "and_unscoped_right": lambda a, b: W.for_account(a) & W.all(),
    "xor_unscoped_right": lambda a, b: W.for_account(a) ^ W.all(),
    "union_unscoped_right": lambda a, b: W.for_account(a).union(W.all()),
    "union_unscoped_left": lambda a, b: W.all().union(W.for_account(a)),
    "union_unscoped_among_many": lambda a, b: W.for_account(a).union(W.for_account(a), W.all()),
    "intersection_unscoped": lambda a, b: W.for_account(a).intersection(W.all()),
    "difference_unscoped": lambda a, b: W.for_account(a).difference(W.all()),
    # sliced operands (Django would rebuild them through the unguarded base manager)
    "or_sliced_unscoped": lambda a, b: W.all()[:10] | W.filter(pk=-1),
    "or_sliced_scoped_left": lambda a, b: W.for_account(a)[:10] | W.for_account(a),
    "or_sliced_scoped_right": lambda a, b: W.for_account(a) | W.for_account(a)[:10],
    "xor_sliced_scoped": lambda a, b: W.for_account(a)[:10] ^ W.for_account(a),
    # different accounts / different scopes
    "or_cross_account": lambda a, b: W.for_account(a) | W.for_account(b),
    "and_cross_account": lambda a, b: W.for_account(a) & W.for_account(b),
    "union_cross_account": lambda a, b: W.for_account(a).union(W.for_account(b)),
    "intersection_cross_account": lambda a, b: W.for_account(a).intersection(W.for_account(b)),
    "or_account_with_unscoped": lambda a, b: W.for_account(a) | W.unscoped(),
    # a plain, unguarded queryset of an owned model
    "union_base_manager": lambda a, b: W.for_account(a).union(Widget._base_manager.all()),
}


@pytest.mark.parametrize("name", sorted(BAD_COMBINATIONS))
def test_bad_combinations_are_refused(widgets, name):
    a, b, _wa, _wb = widgets
    with pytest.raises(UnscopedQueryError):
        list(BAD_COMBINATIONS[name](a, b))


GOOD_COMBINATIONS = {
    "or_same_account": (lambda a, b: W.for_account(a) | W.for_account(a).filter(name="x"),
                        ["mine"]),
    "and_same_account": (lambda a, b: W.for_account(a) & W.for_account(a), ["mine"]),
    "xor_same_account": (lambda a, b: W.for_account(a) ^ W.for_account(a).filter(pk=-1),
                         ["mine"]),
    "union_same_account": (lambda a, b: W.for_account(a).union(W.for_account(a)), ["mine"]),
    "union_sliced_same_account": (lambda a, b: W.for_account(a)[:5].union(W.for_account(a)),
                                  ["mine"]),
    "difference_same_account": (lambda a, b: W.for_account(a).difference(W.for_account(a)),
                                []),
    "or_unscoped_both": (lambda a, b: W.unscoped() | W.unscoped(), ["mine", "theirs"]),
}


@pytest.mark.parametrize("name", sorted(GOOD_COMBINATIONS))
def test_same_scope_combinations_work(widgets, name):
    a, b, _wa, _wb = widgets
    build, expected = GOOD_COMBINATIONS[name]
    combined = build(a, b)
    assert sorted(w.name for w in combined) == expected
    assert isinstance(combined, type(W.all()))  # still guarded, never a plain QuerySet


def test_related_querysets_combine(widgets):
    a, _b, wa, _wb = widgets
    WidgetPart.objects.create(account=a, widget=wa, label="bolt")
    WidgetPart.objects.create(account=a, widget=wa, label="nut")
    combined = wa.parts.filter(label="bolt") | wa.parts.filter(label="nut")
    assert sorted(p.label for p in combined) == ["bolt", "nut"]


# --- Subqueries: filter(x__in=qs), Subquery(qs), Exists(qs) ------------------------------------


def test_in_filter_with_unscoped_queryset_is_refused(widgets):
    a, _b, _wa, _wb = widgets
    with pytest.raises(UnscopedQueryError):
        W.for_account(a).filter(pk__in=W.all().values("pk"))
    # also when the outer query is an unguarded model
    with pytest.raises(UnscopedQueryError):
        Account.objects.filter(widget__in=W.all())


def test_subquery_with_unscoped_queryset_is_refused(widgets):
    """The reviewer's pooling probe: read another account's widget name via Subquery."""
    a, _b, _wa, _wb = widgets
    others = W.exclude(account=OuterRef("account")).values("name")[:1]
    with pytest.raises(UnscopedQueryError):
        list(W.for_account(a).annotate(other=Subquery(others)))


def test_exists_with_unscoped_queryset_is_refused(widgets):
    a, _b, _wa, _wb = widgets
    with pytest.raises(UnscopedQueryError):
        list(W.for_account(a).filter(Exists(W.exclude(account=OuterRef("account")))))
    with pytest.raises(UnscopedQueryError):
        list(Account.objects.filter(Exists(W.filter(account=OuterRef("pk")))))


def test_scoped_subqueries_work(widgets):
    a, _b, wa, _wb = widgets
    WidgetPart.objects.create(account=a, widget=wa, label="bolt")
    own = W.for_account(a)
    assert list(own.filter(pk__in=own.values("pk"))) == [wa]
    named = own.annotate(n=Subquery(own.filter(pk=OuterRef("pk")).values("name")[:1]))
    assert [w.n for w in named] == ["mine"]
    assert list(own.filter(Exists(WidgetPart.objects.for_account(a).filter(
        widget=OuterRef("pk"))))) == [wa]
    # a related manager's queryset counts as scoped inside a subquery too
    assert list(own.filter(pk__in=a.widget_set.values("pk"))) == [wa]


def test_union_with_unguarded_left_operand_is_refused(widgets):
    """An owned query hidden inside a union started from a non-owned model."""
    pooled = Account.objects.values_list("name").union(W.values_list("name"))
    with pytest.raises(UnscopedQueryError):
        list(pooled)


def test_union_with_unguarded_left_and_scoped_operand_works(widgets):
    a, _b, _wa, _wb = widgets
    combined = Account.objects.values_list("name").union(W.for_account(a).values_list("name"))
    assert sorted(name for (name,) in combined) == ["Shop A", "Shop B", "mine"]


def test_any_compile_of_unscoped_query_raises(widgets):
    with pytest.raises(UnscopedQueryError):
        str(W.all().query)
    assert "scoping_app_widget" in str(W.for_account(widgets[0]).query)


# --- exclude() across a multi-valued relation (Django builds an inner subquery) ----------------


@pytest.fixture
def parts(widgets):
    """a: 'mine' (parts bolt+nut), 'mine2' (bolt). b: 'theirs' (bolt)."""
    a, b, wa, wb = widgets
    wa2 = Widget.objects.create(account=a, name="mine2")
    WidgetPart.objects.create(account=a, widget=wa, label="bolt")
    WidgetPart.objects.create(account=a, widget=wa, label="nut")
    WidgetPart.objects.create(account=a, widget=wa2, label="bolt")
    WidgetPart.objects.create(account=b, widget=wb, label="bolt")
    return a, b


def _names(qs):
    return sorted(w.name for w in qs)


def test_scoped_exclude_across_relation(parts):
    a, _b = parts
    assert _names(W.for_account(a).exclude(parts__label="nut")) == ["mine2"]


def test_scoped_negated_q_across_relation(parts):
    a, _b = parts
    assert _names(W.for_account(a).filter(~Q(parts__label="nut"))) == ["mine2"]


def test_related_manager_exclude_across_relation(parts):
    a, _b = parts
    assert _names(a.widget_set.exclude(parts__label="nut")) == ["mine2"]


def test_unscoped_exclude_across_relation(parts):
    assert _names(W.unscoped().exclude(parts__label="nut")) == ["mine2", "theirs"]
    request = RequestFactory().get("/")
    admin_qs = AccountOwnedAdmin(Widget, admin.site).get_queryset(request)
    assert _names(admin_qs.exclude(parts__label="nut")) == ["mine2", "theirs"]


def test_unset_exclude_across_relation_still_raises(parts):
    with pytest.raises(UnscopedQueryError):
        list(W.exclude(parts__label="nut"))


def test_chaining_keeps_queryset_unscoped(widgets):
    qs = Widget.objects.filter(name="mine").exclude(name="x").order_by("name").distinct()
    with pytest.raises(UnscopedQueryError):
        list(qs)


# --- for_account() scopes, and the scope survives chaining ------------------------------


def test_for_account_filters_other_accounts(widgets):
    a, b, wa, wb = widgets
    assert list(Widget.objects.for_account(a)) == [wa]
    assert list(Widget.objects.for_account(b)) == [wb]


def test_for_account_scope_survives_chaining(widgets):
    a, _b, wa, _wb = widgets
    qs = Widget.objects.for_account(a).filter(name__startswith="m").order_by("-id")
    assert list(qs) == [wa]
    assert list(qs.values_list("name", flat=True)) == ["mine"]
    assert qs.count() == 1
    assert qs.exists()
    # Chaining after for_account can never widen the result to another account.
    assert not Widget.objects.for_account(a).filter(name="theirs").exists()


def test_for_account_get_cannot_reach_other_account(widgets):
    a, _b, _wa, wb = widgets
    with pytest.raises(Widget.DoesNotExist):
        Widget.objects.for_account(a).get(pk=wb.pk)


def test_scoped_update_and_delete_touch_only_own_rows(widgets):
    a, _b, _wa, wb = widgets
    Widget.objects.for_account(a).update(name="renamed")
    Widget.objects.for_account(a).delete()
    wb.refresh_from_db()
    assert wb.name == "theirs"


def test_for_account_rejects_none(widgets):
    with pytest.raises(ValueError):
        Widget.objects.for_account(None)


def test_unscoped_sees_every_account(widgets):
    assert Widget.objects.unscoped().count() == 2
    assert Widget.objects.unscoped().filter(name="theirs").count() == 1


# --- Writes that create rows are allowed --------------------------------------------------


def test_create_and_bulk_create_are_allowed(two_accounts):
    a, _b = two_accounts
    Widget.objects.create(account=a, name="one")
    Widget.objects.bulk_create([Widget(account=a, name="two"), Widget(account=a, name="three")])
    w = Widget(account=a, name="four")
    w.save()
    w.name = "four-renamed"
    w.save()  # save() updates through Django's plain base manager
    assert Widget.objects.for_account(a).count() == 4


# --- Django internals keep working --------------------------------------------------------


def test_related_managers_count_as_scoped(widgets):
    a, _b, wa, _wb = widgets
    part = WidgetPart.objects.create(account=a, widget=wa, label="bolt")
    assert list(a.widget_set.all()) == [wa]  # reverse FK from Account
    assert list(wa.parts.all()) == [part]  # reverse FK between owned models (product.costs)
    assert wa.parts.count() == 1
    assert wa.parts.filter(label="bolt").exists()


def test_prefetch_related_works(widgets):
    a, _b, wa, _wb = widgets
    WidgetPart.objects.create(account=a, widget=wa, label="bolt")
    [widget] = Widget.objects.for_account(a).prefetch_related("parts")
    assert [p.label for p in widget.parts.all()] == ["bolt"]


def test_forward_fk_access_works(widgets):
    a, _b, wa, _wb = widgets
    fresh = Widget.objects.for_account(a).get(pk=wa.pk)
    assert fresh.account == a
    part = WidgetPart.objects.create(account=a, widget=wa, label="bolt")
    assert WidgetPart.objects.for_account(a).get(pk=part.pk).widget == wa
    wa.refresh_from_db()


def test_deleting_account_cascades_to_owned_rows(widgets):
    a, _b, wa, _wb = widgets
    WidgetPart.objects.create(account=a, widget=wa, label="bolt")
    a.delete()  # the cascade uses Django's plain base manager, not the guard
    assert Widget.objects.unscoped().count() == 1
    assert WidgetPart.objects.unscoped().count() == 0


def test_unique_validation_still_works(widgets):
    a, _b, _wa, _wb = widgets
    # Django checks uniqueness with its own query; the guard must not break it.
    with pytest.raises(ValidationError):
        Widget(account=a, name="mine").full_clean()
    Widget(account=a, name="new-name").full_clean()  # no error


def test_unique_validation_bypass_does_not_leak(widgets):
    a, _b, _wa, _wb = widgets
    with pytest.raises(ValidationError):
        Widget(account=a, name="mine").full_clean()
    # After validation the guard is fully back on.
    with pytest.raises(UnscopedQueryError):
        list(Widget.objects.all())


def test_serializers_round_trip(widgets):
    a, _b, wa, _wb = widgets
    data = serializers.serialize("json", Widget.objects.for_account(a))
    [obj] = serializers.deserialize("json", data)
    assert obj.object.pk == wa.pk
    obj.object.name = "restored"
    obj.save()
    wa.refresh_from_db()
    assert wa.name == "restored"


def test_test_client_force_login_works(two_accounts, client):
    user = Membership.objects.get(account=two_accounts[0]).user
    client.force_login(user)
    assert client.get("/healthz").status_code == 200


# --- Admin uses unscoped() on purpose ---------------------------------------------------------


def test_admin_queryset_is_unscoped(widgets):
    request = RequestFactory().get("/")
    model_admin = AccountOwnedAdmin(Widget, admin.site)
    assert model_admin.get_queryset(request).count() == 2


def test_admin_fk_choices_to_owned_models_work(widgets):
    request = RequestFactory().get("/")
    model_admin = AccountOwnedAdmin(WidgetPart, admin.site)
    field = model_admin.formfield_for_foreignkey(WidgetPart._meta.get_field("widget"), request)
    assert field.queryset.count() == 2


# --- Helpers for views -------------------------------------------------------------------------


def test_get_owned_or_404_returns_own_object(widgets):
    a, _b, wa, _wb = widgets
    assert get_owned_or_404(Widget, a, pk=wa.pk) == wa


def test_get_owned_or_404_hides_other_accounts_objects(widgets):
    a, _b, _wa, wb = widgets
    with pytest.raises(Http404):
        get_owned_or_404(Widget, a, pk=wb.pk)


# --- Account and Membership are not guarded -----------------------------------------------------


def test_account_and_membership_are_not_guarded(two_accounts):
    assert Account.objects.count() == 2
    assert Membership.objects.count() == 2


# --- Static guards ------------------------------------------------------------------------------


def test_views_never_call_unscoped():
    """unscoped() is for the admin and management commands only, never for views or
    for the code views call into (the services adapter and the account mixins)."""
    files = [
        *(PROJECT_ROOT / "web").rglob("*.py"),
        PROJECT_ROOT / "catalog" / "services.py",
        PROJECT_ROOT / "accounts" / "mixins.py",
        # integrations: everything except the admin and migrations (views come in later tasks)
        *(p for p in (PROJECT_ROOT / "integrations").glob("*.py") if p.name != "admin.py"),
    ]
    offenders = [
        str(path.relative_to(PROJECT_ROOT))
        for path in files
        if ".unscoped(" in path.read_text(encoding="utf-8")
    ]
    assert offenders == []


def test_production_settings_do_not_install_test_app():
    from config import settings as production_settings

    assert "tests.scoping_app" not in production_settings.INSTALLED_APPS


def test_combination_error_names_the_operator(widgets):
    a, _b, _wa, _wb = widgets
    with pytest.raises(UnscopedQueryError, match=r"combining with \|") as excinfo:
        W.for_account(a) | W.all()
    assert ".|()" not in str(excinfo.value)
