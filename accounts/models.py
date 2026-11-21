"""Seller accounts and the tenant-scoping guard.

Architecture invariant #1: no seller can ever read another seller's data.

How the guard works (the short version)
---------------------------------------
Every model that belongs to a seller inherits from `AccountOwned`. Its `objects`
manager returns an `AccountScopedQuerySet`. That queryset remembers a *scope state*:

    UNSET     the default: nobody has said which account the query is for
    ACCOUNT   `.for_account(account)` was called: rows are filtered to that account
    UNSCOPED  `.unscoped()` was called: a deliberate "all accounts" query
              (admin and management commands only, never views)
    RELATED   the queryset came from a related manager on an object we already
              hold, e.g. `product.costs.all()`: it is already filtered to that parent

Building a queryset never touches the database, so `.filter()`, `.order_by()` and
friends are always allowed. The check happens at the moment Django would actually
run SQL (iterate, count, get, update, delete, ...). If the state is still UNSET at
that moment, we raise `UnscopedQueryError` instead of running the query. So a
forgotten `for_account()` fails loudly in tests instead of leaking data in production.

Django copies a queryset on every chained call (`_clone`), so we copy the scope state
there too: `Product.objects.for_account(a).filter(...)` stays scoped.
"""

from contextlib import contextmanager
from contextvars import ContextVar

from django.conf import settings
from django.db import models

# --- Scope states -----------------------------------------------------------------------
SCOPE_UNSET = "unset"
SCOPE_ACCOUNT = "account"
SCOPE_UNSCOPED = "unscoped"
SCOPE_RELATED = "related"

# The states that may run SQL. Everything else (only SCOPE_UNSET) is refused.
_ALLOWED_SCOPES = {SCOPE_ACCOUNT, SCOPE_UNSCOPED, SCOPE_RELATED}

# Set to True only while Django validates a model instance (unique checks and
# constraints, see AccountOwned below). Django runs those queries itself through
# `_default_manager`, and we cannot add `.unscoped()` to Django's code. A ContextVar
# is per thread / per async task, so this never affects another request.
_in_model_validation: ContextVar[bool] = ContextVar("in_model_validation", default=False)


@contextmanager
def _allow_django_validation_queries():
    token = _in_model_validation.set(True)
    try:
        yield
    finally:
        _in_model_validation.reset(token)


class Account(models.Model):
    """One seller business. Every seller-owned row points at exactly one Account."""

    name = models.CharField(max_length=120)
    vat_registered = models.BooleanField(default=False)
    target_margin_pct = models.DecimalField(max_digits=5, decimal_places=2, default=20)
    thin_margin_pct = models.DecimalField(max_digits=5, decimal_places=2, default=10)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class Membership(models.Model):
    """Links a login (User) to its Account. One account per user for now."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=20, default="owner")

    def __str__(self):
        return f"{self.user} -> {self.account} ({self.role})"


class UnscopedQueryError(RuntimeError):
    """Raised when an AccountOwned query would run without choosing an account."""


class AccountScopedQuerySet(models.QuerySet):
    """A QuerySet that refuses to run SQL until it has been scoped (see module docstring)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._scope = SCOPE_UNSET

    # --- Choosing a scope ----------------------------------------------------------------

    def for_account(self, account):
        """Only this account's rows. The normal way to read seller data."""
        if account is None:
            # Never let `filter(account=None)` stand in for a real scope.
            raise ValueError("for_account() needs an Account, got None.")
        clone = self.filter(account=account)
        clone._scope = SCOPE_ACCOUNT
        return clone

    def unscoped(self):
        """All accounts' rows, on purpose. Admin and management commands only."""
        clone = self._chain()
        clone._scope = SCOPE_UNSCOPED
        return clone

    # --- Keeping the scope when Django copies the queryset ---------------------------------

    def _clone(self):
        # Every chained call (filter, exclude, order_by, values, slicing, ...) goes
        # through _clone. Without this line the copy would fall back to SCOPE_UNSET.
        clone = super()._clone()
        clone._scope = self._scope
        return clone

    # --- The check itself ----------------------------------------------------------------

    def _check_scope(self, operation):
        if self._scope in _ALLOWED_SCOPES or _in_model_validation.get():
            return
        raise UnscopedQueryError(
            f"{self.model.__name__}.objects.{operation}() ran without an account scope. "
            f"Use .for_account(account) (views) or .unscoped() (admin/commands only)."
        )

    # --- Every place where a QuerySet actually runs SQL ------------------------------------
    # _fetch_all covers: for-loops, list(), len(), bool(), indexing/slicing results,
    # repr(), first()/last()/earliest()/latest() (they evaluate a sliced copy), and
    # values()/values_list() results. The other methods below run SQL without going
    # through _fetch_all, so each one checks on its own. Async methods (acount, aget,
    # ...) call these sync methods, so they are covered too.

    def _fetch_all(self):
        if self._result_cache is None:  # already-fetched results need no new query
            self._check_scope("all")
        super()._fetch_all()

    def iterator(self, chunk_size=None):
        self._check_scope("iterator")
        return super().iterator(chunk_size)

    def aiterator(self, chunk_size=2000):
        # Plain def (not async) so the check runs right away, before any await.
        self._check_scope("aiterator")
        return super().aiterator(chunk_size)

    def get(self, *args, **kwargs):
        self._check_scope("get")
        return super().get(*args, **kwargs)

    def count(self):
        self._check_scope("count")
        return super().count()

    def exists(self):
        self._check_scope("exists")
        return super().exists()

    def contains(self, obj):
        self._check_scope("contains")
        return super().contains(obj)

    def aggregate(self, *args, **kwargs):
        self._check_scope("aggregate")
        return super().aggregate(*args, **kwargs)

    def in_bulk(self, id_list=None, *, field_name="pk"):
        self._check_scope("in_bulk")
        return super().in_bulk(id_list, field_name=field_name)

    def update(self, **kwargs):
        self._check_scope("update")
        return super().update(**kwargs)

    def delete(self):
        self._check_scope("delete")
        return super().delete()

    def explain(self, *, format=None, **options):
        self._check_scope("explain")
        return super().explain(format=format, **options)

    # create() and bulk_create() are not guarded: they insert rows the caller supplies
    # (with an account set by the caller) and read nothing back from other accounts.

    @classmethod
    def as_manager(cls):
        """Like QuerySet.as_manager(), but built on AccountScopedManager (see below)."""
        manager = AccountScopedManager.from_queryset(cls)()
        manager._built_with_as_manager = True
        return manager


class AccountScopedManager(models.Manager):
    """Manager for AccountOwned models.

    Django builds related managers (`account.widget_set`, `product.costs`) by
    subclassing the model's default manager class, which is this one. A related manager
    has an `instance` (the parent object, e.g. the product) and filters every query to
    that parent. Reaching it requires already holding the parent, which a view only gets
    through a scoped query, so such querysets count as scoped (SCOPE_RELATED).

    A plain `Model.objects` has no `instance`, so its querysets start as SCOPE_UNSET.
    """

    def get_queryset(self):
        queryset = super().get_queryset()
        if getattr(self, "instance", None) is not None:
            queryset._scope = SCOPE_RELATED
        return queryset


class AccountOwned(models.Model):
    """Abstract base for every model that belongs to one seller Account.

    Note: we keep Meta.base_manager_name unset on purpose. Django then uses a plain,
    unguarded Manager for its own internal work (cascade deletes, `obj.account` FK
    access, save(), refresh_from_db()), which never returns another seller's rows to
    our code by itself.
    """

    account = models.ForeignKey(Account, on_delete=models.CASCADE)

    objects = AccountScopedQuerySet.as_manager()

    class Meta:
        abstract = True

    # Django checks unique fields and constraints with its own queries through
    # `_default_manager` (our guarded manager), e.g. during ModelForm validation.
    # Those queries only answer "does a clashing row exist?" for *this* instance, so we
    # let them through while Django validates.
    def validate_unique(self, exclude=None):
        with _allow_django_validation_queries():
            super().validate_unique(exclude=exclude)

    def validate_constraints(self, exclude=None):
        with _allow_django_validation_queries():
            super().validate_constraints(exclude=exclude)
