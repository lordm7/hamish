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

Where the scope is stored
-------------------------
The scope lives on the queryset's SQL object (`queryset.query`, our
`AccountScopedQuery`). Django copies that object on every chained call (filter,
values, slicing, ...) and also when a queryset is put inside `Subquery()` or
`Exists()`. Each copy keeps the scope, so `for_account(a).filter(...)` stays scoped.

Where the checks happen
-----------------------
The backstop: `AccountScopedQuery.get_compiler()`. Django must get a compiler to turn
*any* query into SQL (a top-level query, a subquery, each part of a union), so an
UNSET query can never become SQL, wherever it is hidden. On top of that, the queryset
checks early, so the error points at the line that made the mistake:

1. Running the queryset (iterate, len, get, count, exists, update, delete, ...).
2. Using it inside another query: `filter(x__in=qs)` raises when the filter is built
   (`resolve_expression`); `Subquery(qs)` and `Exists(qs)` raise when the outer query
   is compiled. Rule: a subquery over an owned model must start from
   `for_account(...)` (or a related manager), even a correlated one with `OuterRef`.
3. Combining querysets (`|`, `&`, `^`, `union`, `intersection`, `difference`) started
   from an owned queryset: every owned operand must be scoped, and all must have the
   *same* scope (same account, or all unscoped, or all related). A sliced operand is
   refused for `|` and `^`, because Django would rebuild it through the plain,
   unguarded base manager.

One Django detail: `exclude()` across a multi-valued relation (e.g.
`exclude(parts__label="nut")`) makes Django build a brand-new inner query
(`Query.split_exclude`). That inner query is tied to the outer row, so it inherits the
outer query's scope (see `AccountScopedQuery.split_exclude`).

Known limitations (not covered by the guard; code review must catch these)
-------------------------------------------------------------------------
- Joins that *start* from an unguarded model, e.g.
  `Account.objects.filter(product__sku=...)` or `Account.objects.values("product__name")`.
- A union *started from a non-owned model* only gets the compile-time check (each owned
  operand must be scoped); the same-account rule is not applied there, so
  `Account.objects.values_list("name").union(P.for_account(a)..., P.for_account(b)...)`
  would mix two accounts. Start unions from an owned queryset.
- Raw SQL (`.raw()`, `connection.cursor()`) and `Model._base_manager`.
- Side effect: `str(qs.query)` on an UNSET queryset also raises (it compiles SQL).
"""

from contextlib import contextmanager
from contextvars import ContextVar

from django.conf import settings
from django.db import models
from django.db.models.sql import Query

# --- Scope states -----------------------------------------------------------------------
SCOPE_UNSET = "unset"
SCOPE_ACCOUNT = "account"
SCOPE_UNSCOPED = "unscoped"
SCOPE_RELATED = "related"

# The states that may run SQL. Everything else (only SCOPE_UNSET) is refused.
_ALLOWED_SCOPES = {SCOPE_ACCOUNT, SCOPE_UNSCOPED, SCOPE_RELATED}

# Used only inside AccountScopedQuery.split_exclude: the scope that a freshly built
# inner query should start with.
_inherited_scope: ContextVar[tuple | None] = ContextVar("inherited_scope", default=None)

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
    # Set only by seed_demo: demo accounts use the fake market provider, never real search.
    is_demo = models.BooleanField(default=False)
    # Send the weekly market-check email (price alerts) to this account's owner.
    market_email = models.BooleanField(default=True)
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


def _raise_unscoped(model, operation):
    raise UnscopedQueryError(
        f"Refused an unscoped {model.__name__} query ({operation}). "
        f"Use .for_account(account) (views) or .unscoped() (admin/commands only)."
    )


class AccountScopedQuery(Query):
    """Django's SQL query object, plus the scope.

    `scope` is a pair: (state, account id). The account id is only set for
    SCOPE_ACCOUNT; it lets us refuse combining two different accounts' querysets.
    Query.clone() copies every attribute, so the scope travels with each copy.
    """

    scope = (SCOPE_UNSET, None)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        inherited = _inherited_scope.get()
        if inherited is not None:  # only while split_exclude is building its inner query
            self.scope = inherited

    def get_compiler(self, *args, **kwargs):
        # The backstop. Every way of turning this query into SQL asks for a compiler
        # first: top-level queries, subqueries (Query.as_sql calls this) and each part
        # of a union. So an UNSET query never reaches the database.
        # (Django's update/delete/cascade code switches to other Query classes or the
        # plain base manager; the queryset has already checked those operations.)
        if self.scope[0] not in _ALLOWED_SCOPES and not _in_model_validation.get():
            _raise_unscoped(self.model, "compile")
        return super().get_compiler(*args, **kwargs)

    def split_exclude(self, *args, **kwargs):
        # For exclude() across a multi-valued relation Django builds a NEW inner query
        # with `self.__class__(self.model)`, which would start UNSET. That inner query
        # only checks rows linked to the outer row, so it gets the outer query's scope.
        token = _inherited_scope.set(self.scope)
        try:
            return super().split_exclude(*args, **kwargs)
        finally:
            _inherited_scope.reset(token)


class AccountScopedQuerySet(models.QuerySet):
    """A QuerySet that refuses to run SQL until it has been scoped (see module docstring)."""

    def __init__(self, model=None, query=None, using=None, hints=None):
        if query is None:
            query = AccountScopedQuery(model)
        super().__init__(model=model, query=query, using=using, hints=hints)

    # The scope is read from and written to the SQL query object (see AccountScopedQuery).
    # getattr with a default: a plain Query (never ours in practice) counts as UNSET.
    @property
    def _scope_key(self):
        return getattr(self._query, "scope", (SCOPE_UNSET, None))

    @property
    def _scope(self):
        return self._scope_key[0]

    def _with_scope(self, state, account_id=None):
        clone = self._chain()
        clone._query.scope = (state, account_id)
        return clone

    # --- Choosing a scope ----------------------------------------------------------------

    def for_account(self, account):
        """Only this account's rows. The normal way to read seller data."""
        if account is None or account.pk is None:
            # Never let `filter(account=None)` stand in for a real scope.
            raise ValueError("for_account() needs a saved Account.")
        return self.filter(account=account)._with_scope(SCOPE_ACCOUNT, account.pk)

    def unscoped(self):
        """All accounts' rows, on purpose. Admin and management commands only."""
        return self._with_scope(SCOPE_UNSCOPED)

    # --- The check itself ----------------------------------------------------------------

    def _check_scope(self, operation):
        if self._scope in _ALLOWED_SCOPES or _in_model_validation.get():
            return
        _raise_unscoped(self.model, operation)

    # --- 1. Every place where a QuerySet actually runs SQL ---------------------------------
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

    # --- 2. Used inside another query: filter(x__in=qs) -----------------------------------

    def resolve_expression(self, *args, **kwargs):
        # Django calls this when the queryset is a filter value, e.g. filter(pk__in=qs).
        # Checking here gives the error where the filter is written. Subquery(qs) and
        # Exists(qs) skip this method; AccountScopedQuery.get_compiler catches those.
        self._check_scope("subquery")
        return super().resolve_expression(*args, **kwargs)

    # Keep Django's marker: without it the manager would copy this method and look like
    # an expression itself.
    resolve_expression.queryset_only = True

    # --- 3. Combining querysets -------------------------------------------------------------

    def _check_combinable(self, operator, others, refuse_slices=False):
        """All operands (self included, checked once) must share one valid scope."""
        operation = f"combining with {operator}"
        for other in (self, *others):
            if isinstance(other, AccountScopedQuerySet):
                other._check_scope(operation)
                if other._scope_key != self._scope_key:
                    raise UnscopedQueryError(
                        f"{operation}: cannot combine querysets with different scopes "
                        f"({self._scope_key} and {other._scope_key})."
                    )
                if refuse_slices and not other.query.can_filter():
                    raise UnscopedQueryError(
                        f"{operation}: a sliced queryset cannot be combined; Django would "
                        f"rebuild it without the account guard. Slice after combining."
                    )
            elif isinstance(other, models.QuerySet) and issubclass(other.model, AccountOwned):
                # e.g. a queryset from Model._base_manager: owned rows with no guard.
                _raise_unscoped(other.model, operation)
            # Querysets of non-owned models (e.g. a public Channel list) carry no seller
            # data, so union() with them is allowed.

    def __and__(self, other):
        self._check_combinable("&", [other])
        return super().__and__(other)

    def __or__(self, other):
        self._check_combinable("|", [other], refuse_slices=True)
        return super().__or__(other)

    def __xor__(self, other):
        self._check_combinable("^", [other], refuse_slices=True)
        return super().__xor__(other)

    def _combinator_query(self, combinator, *other_qs, all=False):
        # union(), intersection() and difference() all go through here. The result is a
        # copy of self, so it keeps self's scope (which every operand now shares).
        self._check_combinable(combinator, other_qs)
        return super()._combinator_query(combinator, *other_qs, all=all)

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
            queryset._query.scope = (SCOPE_RELATED, None)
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
