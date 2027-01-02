"""Fingerprint existing addresses; preserve exact user rows and order snapshots."""
import hashlib
import json
import unicodedata

from django.db import migrations, models


def fingerprint(address):
    # Freeze the normalization algorithm here so historical migration is reproducible.
    fields = ("line1", "line2", "city", "state", "postal_code", "country")
    parts = [" ".join(unicodedata.normalize("NFKC", str(getattr(address, field) or "")).casefold().split()) for field in fields]
    parts[4] = parts[4].replace(" ", "")
    if parts[5] in {"in", "ind", "india", "republic of india"}:
        parts[5] = "india"
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def backfill(apps, schema_editor):
    Address = apps.get_model("accounts", "UserAddress")
    current_user = None
    seen = set()
    batch = []
    alias = schema_editor.connection.alias
    for address in Address.objects.using(alias).order_by("user_id", "-is_default", "-created_at", "id").iterator(chunk_size=1000):
        if address.user_id != current_user:
            current_user = address.user_id
            seen.clear()
        value = fingerprint(address)
        if value not in seen:
            address.identity_hash = value
            batch.append(address)
            seen.add(value)
        # Duplicate rows stay untouched with null fingerprint. Do not delete
        # or overwrite an existing customer's address or historical snapshot.
        if len(batch) >= 1000:
            Address.objects.using(alias).bulk_update(batch, ["identity_hash"])
            batch.clear()
    if batch:
        Address.objects.using(alias).bulk_update(batch, ["identity_hash"])


class Migration(migrations.Migration):
    dependencies = [("accounts", "0003_multifactorstate")]

    operations = [
        migrations.AddField(
            model_name="useraddress", name="identity_hash",
            field=models.CharField(max_length=64, null=True, editable=False),
        ),
        migrations.RunPython(backfill, migrations.RunPython.noop),
        migrations.AlterModelOptions(
            name="useraddress", options={"ordering": ["-is_default", "-created_at", "id"]},
        ),
        migrations.AddConstraint(
            model_name="useraddress",
            constraint=models.UniqueConstraint(fields=("user", "identity_hash"), name="account_address_identity_unique"),
        ),
    ]
