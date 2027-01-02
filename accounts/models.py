from django.contrib.auth.models import AbstractUser
from django.db import models

from .address_identity import ADDRESS_FIELDS, identity_for_address


class User(AbstractUser):
    class Role(models.TextChoices):
        CUSTOMER = "customer", "Customer"
        ADMIN = "admin", "Admin"
        SUPER_ADMIN = "super_admin", "Super Admin"

    email = models.EmailField(unique=True)
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.CUSTOMER)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["username"]

    def __str__(self) -> str:
        return self.email


class UserProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    phone = models.CharField(max_length=30, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"Profile for {self.user.email}"


class UserAddress(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="addresses")
    label = models.CharField(max_length=50, default="Home")
    line1 = models.CharField(max_length=255)
    line2 = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=100)
    postal_code = models.CharField(max_length=20)
    country = models.CharField(max_length=100)
    # Null is retained only for pre-existing duplicate rows, for audit/history.
    identity_hash = models.CharField(max_length=64, null=True, editable=False)
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-is_default", "-created_at", "id"]
        constraints = [models.UniqueConstraint(fields=("user", "identity_hash"), name="account_address_identity_unique")]

    def save(self, *args, **kwargs):
        update_fields = kwargs.get("update_fields")
        if self._state.adding or update_fields is None or set(ADDRESS_FIELDS).intersection(update_fields):
            self.identity_hash = identity_for_address(self)
            if update_fields is not None:
                kwargs["update_fields"] = set(update_fields) | {"identity_hash"}
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.label}: {self.line1}, {self.city}"


class MultiFactorState(models.Model):
    """Authenticator configuration; never exposed through admin or profile serializers."""
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="mfa_state")
    encrypted_secret = models.TextField(blank=True, default="")
    enabled = models.BooleanField(default=False)
    setup_expires_at = models.DateTimeField(null=True, blank=True)
    last_step = models.BigIntegerField(default=-1)
    generation = models.CharField(max_length=64, blank=True, default="")
    recovery_hashes = models.JSONField(default=list, blank=True)
    failed_attempts = models.PositiveSmallIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)


class MailRelayRequest(models.Model):
    """One-time authorization for an exact mail request; never stores mail content."""
    request_id = models.UUIDField(primary_key=True, editable=False)
    body_sha256 = models.CharField(max_length=64, editable=False)
    expires_at = models.DateTimeField(db_index=True)
    claimed_at = models.DateTimeField(null=True, editable=False)


class RelayResetRate(models.Model):
    """Fixed-window reset quotas; keys are HMACs, not addresses or IPs."""
    key = models.CharField(max_length=64, primary_key=True, editable=False)
    hour = models.DateTimeField(db_index=True)
    count = models.PositiveSmallIntegerField(default=0)
