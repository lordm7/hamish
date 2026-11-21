"""Two small AccountOwned models used only by the scoping tests.

Widget    -> owned by an Account (like Product later).
WidgetPart -> owned by an Account and hangs off a Widget (like ProductCost later),
              so we can test related managers such as `widget.parts.all()`.
"""

from django.db import models

from accounts.models import AccountOwned


class Widget(AccountOwned):
    name = models.CharField(max_length=50)

    class Meta:
        constraints = [
            # Same shape as Product's planned unique (account, sku): lets us check
            # that Django's own unique validation still works under the guard.
            models.UniqueConstraint(
                fields=["account", "name"], name="uniq_widget_name_per_account"
            ),
        ]

    def __str__(self):
        return self.name


class WidgetPart(AccountOwned):
    widget = models.ForeignKey(Widget, on_delete=models.CASCADE, related_name="parts")
    label = models.CharField(max_length=50)

    def __str__(self):
        return self.label
