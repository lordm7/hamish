"""Create the 7 sales channels every seller can choose from.

Channels are global rows (not owned by an account). Re-running is safe: update_or_create
matches on the code.
"""

from django.db import migrations

CHANNELS = [
    # (code, name_en, name_ar, kind)
    ("amazon_sa", "Amazon.sa", "أمازون السعودية", "marketplace"),
    ("noon", "Noon", "نون", "marketplace"),
    ("salla", "Salla", "سلة", "own_store"),
    ("zid", "Zid", "زد", "own_store"),
    ("shopify", "Shopify", "شوبيفاي", "own_store"),
    ("physical", "Physical shop", "متجر فعلي", "physical"),
    ("other", "Other", "أخرى", "marketplace"),
]


def seed_channels(apps, schema_editor):
    Channel = apps.get_model("catalog", "Channel")
    for code, name_en, name_ar, kind in CHANNELS:
        Channel.objects.update_or_create(
            code=code, defaults={"name_en": name_en, "name_ar": name_ar, "kind": kind}
        )


def remove_channels(apps, schema_editor):
    Channel = apps.get_model("catalog", "Channel")
    Channel.objects.filter(code__in=[c[0] for c in CHANNELS]).delete()


class Migration(migrations.Migration):
    dependencies = [("catalog", "0001_initial")]

    operations = [migrations.RunPython(seed_channels, remove_channels)]
