# Per-device auth tokens (docs/v2/types/auth.md "Per-device tokens").
#
# Creates core.AuthToken and copies every existing rest_framework.authtoken key into it
# (SHA-256 digest of the same key), so devices that are signed in keep working after the
# deploy. Legacy rows are left in place (non-destructive, and old workers still running
# during a rolling deploy keep authenticating); the new code deletes them on any
# revocation and the nightly purge drops them once past the TTL.

import hashlib
from datetime import timedelta

import django.db.models.deletion
import django.utils.timezone
import uuid
from django.conf import settings
from django.db import migrations, models


def copy_legacy_tokens(apps, schema_editor):
    try:
        Token = apps.get_model("authtoken", "Token")
    except LookupError:
        return
    AuthToken = apps.get_model("core", "AuthToken")
    days = getattr(settings, "AUTH_TOKEN_TTL_DAYS", 30)
    ttl = timedelta(days=float(days)) if days else None
    rows = []
    for legacy in Token.objects.all().iterator():
        digest = hashlib.sha256(legacy.key.encode("utf-8")).hexdigest()
        rows.append(
            AuthToken(
                user_id=legacy.user_id,
                digest=digest,
                key_prefix=legacy.key[:8],
                device_label="Signed-in device",
                created_at=legacy.created,
                expires_at=(legacy.created + ttl) if ttl else None,
            )
        )
    AuthToken.objects.bulk_create(rows, batch_size=500, ignore_conflicts=True)


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0016_legal_profile'),
        ('authtoken', '0004_alter_tokenproxy_options'),
    ]

    operations = [
        migrations.CreateModel(
            name='AuthToken',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('digest', models.CharField(max_length=64, unique=True)),
                ('key_prefix', models.CharField(blank=True, default='', max_length=8)),
                ('device_label', models.CharField(blank=True, default='', max_length=128)),
                ('user_agent', models.CharField(blank=True, default='', max_length=256)),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('last_used_at', models.DateTimeField(blank=True, null=True)),
                ('expires_at', models.DateTimeField(blank=True, null=True)),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='auth_tokens', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['-created_at'],
                'indexes': [models.Index(fields=['user', '-created_at'], name='core_authtoken_user_created'), models.Index(fields=['expires_at'], name='core_authtoken_expires')],
            },
        ),
        migrations.RunPython(copy_legacy_tokens, migrations.RunPython.noop),
    ]
