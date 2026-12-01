# Listing.own_shipping can now be empty (None = "not entered yet").
#
# Before this, an empty shipping field was saved as 0, so "I don't know yet" and "it
# really costs me nothing" looked the same, and self-ship profits left shipping out
# without saying so. The data step turns those self-ship zeros into "not entered yet",
# so their profit shows as "at most" until the seller enters the real cost. Listings
# the marketplace fulfils (FBA/FBN/FBP) and physical-shop listings keep their 0: nobody
# ships those orders, so 0 is the right number there.

from django.db import migrations, models


def zeros_to_unknown(apps, schema_editor):
    Listing = apps.get_model("catalog", "Listing")
    Listing.objects.filter(own_shipping=0, fulfilment_method="").exclude(
        channel__kind="physical"
    ).update(own_shipping=None)


def unknown_to_zeros(apps, schema_editor):
    """Going back: the old column cannot be empty, so "not entered" becomes 0 again."""
    Listing = apps.get_model("catalog", "Listing")
    Listing.objects.filter(own_shipping__isnull=True).update(own_shipping=0)


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0001_initial"),
    ]

    operations = [
        migrations.AlterField(
            model_name="listing",
            name="own_shipping",
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=10, null=True),
        ),
        migrations.RunPython(zeros_to_unknown, unknown_to_zeros),
    ]
