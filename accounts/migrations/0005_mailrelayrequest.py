from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0004_address_identity")]

    operations = [
        migrations.CreateModel(
            name="MailRelayRequest",
            fields=[
                ("request_id", models.UUIDField(editable=False, primary_key=True, serialize=False)),
                ("body_sha256", models.CharField(editable=False, max_length=64)),
                ("expires_at", models.DateTimeField(db_index=True)),
                ("claimed_at", models.DateTimeField(editable=False, null=True)),
            ],
        ),
        migrations.CreateModel(
            name="RelayResetRate",
            fields=[
                ("key", models.CharField(editable=False, max_length=64, primary_key=True, serialize=False)),
                ("hour", models.DateTimeField(db_index=True)),
                ("count", models.PositiveSmallIntegerField(default=0)),
            ],
        ),
    ]
