"""RFC 6238 TOTP, encrypted secrets, atomic replay prevention and one-use recovery.

No credentials or secret are logged. Session challenges contain no passwords.
The optional second factor is enforced on *all* authenticated session paths.
"""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from datetime import timedelta
from urllib.parse import quote, urlencode

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.contrib.auth import get_user_model, login, logout
from django.db import transaction
from django.utils import timezone

from .models import MultiFactorState


CHALLENGE_KEY = "commercehub_mfa_challenge"
GENERATION_KEY = "commercehub_mfa_generation"
MAX_ATTEMPTS = 5
LOCK_TIME = timedelta(minutes=5)
CHALLENGE_LIFETIME = 300
SETUP_LIFETIME = timedelta(minutes=10)
GENERIC_CODE_ERROR = "We couldn't verify that code. Try a new authenticator code or an unused recovery code."
LOCK_ERROR = "Too many attempts. Wait five minutes before trying again."


class MFAError(Exception):
    def __init__(self, detail=GENERIC_CODE_ERROR, status=400):
        super().__init__(detail)
        self.status = status


def _cipher():
    # Domain-separated key; deployments must preserve their strong SECRET_KEY.
    key = hmac.new(settings.SECRET_KEY.encode(), b"CommerceHub TOTP encryption v1", hashlib.sha256).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def _encrypt(secret):
    return _cipher().encrypt(secret.encode()).decode()


def _decrypt(encrypted):
    return _cipher().decrypt(encrypted.encode()).decode()


def _counter():
    return int(time.time()) // 30


def totp_code(secret, step):
    """RFC 4226 dynamic truncation; RFC 6238 SHA-1, six digits, 30 seconds."""
    key = base64.b32decode(secret, casefold=True)
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 15
    value = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7fffffff
    return f"{value % 1_000_000:06d}"


def _recovery_digest(code):
    return hmac.new(settings.SECRET_KEY.encode(), b"CommerceHub recovery v1:" + code.encode(), hashlib.sha256).hexdigest()


def _recovery_codes():
    codes = [secrets.token_hex(16).upper() for _ in range(8)]
    return ["-".join(code[i:i + 8] for i in range(0, 32, 8)) for code in codes], [_recovery_digest(code) for code in codes]


def _normalized_recovery(code):
    compact = code.replace("-", "").replace(" ", "").upper()
    if len(compact) == 32 and all(c in "0123456789ABCDEF" for c in compact):
        return compact
    return None


def _locked(state, now):
    if state.locked_until and state.locked_until > now:
        return True
    if state.locked_until:
        state.failed_attempts = 0
        state.locked_until = None
    return False


def _fail(state, now):
    state.failed_attempts += 1
    if state.failed_attempts >= MAX_ATTEMPTS:
        state.locked_until = now + LOCK_TIME
    state.save(update_fields=["failed_attempts", "locked_until"])
    return MFAError(LOCK_ERROR, 429) if state.locked_until else MFAError()


def _verify(state, code, *, allow_recovery):
    """Called with a row lock; updates accepted step or consumes recovery code."""
    if not isinstance(code, str) or len(code) > 100:
        return False
    code = code.strip()
    if len(code) == 6 and code.isascii() and code.isdigit():
        try:
            secret = _decrypt(state.encrypted_secret)
        except (InvalidToken, ValueError, TypeError):
            return False
        step_now = _counter()
        # At most +/- one 30-second interval for clock skew.
        for step in (step_now, step_now - 1, step_now + 1):
            if step > state.last_step and hmac.compare_digest(totp_code(secret, step), code):
                state.last_step = step
                return True
    if allow_recovery:
        normalized = _normalized_recovery(code)
        if normalized:
            digest = _recovery_digest(normalized)
            for index, stored in enumerate(state.recovery_hashes):
                if hmac.compare_digest(stored, digest):
                    state.recovery_hashes = state.recovery_hashes[:index] + state.recovery_hashes[index + 1:]
                    return True
    return False


def _set_generation(request, state):
    if state and state.generation:
        request.session[GENERATION_KEY] = state.generation
    else:
        request.session.pop(GENERATION_KEY, None)


def clear_challenge(request):
    request.session.pop(CHALLENGE_KEY, None)


def begin_login(request, user, scope="api"):
    """Return True when a second factor is required; otherwise authenticate."""
    state = MultiFactorState.objects.filter(user=user).first()
    if state and state.enabled:
        # A different account must not remain signed in during a challenge.
        logout(request)
        request.session.cycle_key()
        request.session[CHALLENGE_KEY] = {
            "id": user.pk, "scope": scope, "issued": int(time.time()),
            "auth_hash": user.get_session_auth_hash(),
        }
        return True
    clear_challenge(request)
    login(request, user)
    _set_generation(request, state)
    return False


def complete_login(request, code, scope="api"):
    """Consume a pending password-authenticated challenge, or raise MFAError."""
    challenge = request.session.get(CHALLENGE_KEY)
    if not challenge or challenge.get("scope") != scope or not 0 <= int(time.time()) - challenge.get("issued", 0) <= CHALLENGE_LIFETIME:
        clear_challenge(request)
        raise MFAError("Your sign-in expired. Enter your email and password again.", 401)
    error = None
    user = None
    with transaction.atomic():
        user = get_user_model().objects.filter(pk=challenge.get("id"), is_active=True).first()
        state = MultiFactorState.objects.select_for_update().filter(user=user).first() if user else None
        if (not user or user.role not in {"customer", "admin", "super_admin"} or not state or not state.enabled
                or not hmac.compare_digest(user.get_session_auth_hash(), challenge.get("auth_hash", ""))
                or scope == "admin" and user.role not in {"admin", "super_admin"}):
            clear_challenge(request)
            error = MFAError("Your sign-in expired. Enter your email and password again.", 401)
        else:
            now = timezone.now()
            if _locked(state, now):
                error = MFAError(LOCK_ERROR, 429)
            elif not _verify(state, code, allow_recovery=True):
                error = _fail(state, now)
            else:
                state.failed_attempts = 0
                state.locked_until = None
                state.save(update_fields=["last_step", "recovery_hashes", "failed_attempts", "locked_until"])
    if error:
        raise error
    # Explicit backend: user was reloaded after first-factor challenge.
    clear_challenge(request)
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    _set_generation(request, state)
    return user


def begin_setup(user, password):
    error = None
    with transaction.atomic():
        state, _ = MultiFactorState.objects.select_for_update().get_or_create(user=user)
        now = timezone.now()
        if _locked(state, now):
            error = MFAError(LOCK_ERROR, 429)
        elif state.enabled:
            error = MFAError("Two-step verification is already enabled.")
        elif not isinstance(password, str) or not user.check_password(password):
            error = _fail(state, now)
        else:
            secret = base64.b32encode(secrets.token_bytes(20)).decode()
            state.encrypted_secret = _encrypt(secret)
            state.setup_expires_at = now + SETUP_LIFETIME
            state.last_step = -1
            state.failed_attempts = 0
            state.locked_until = None
            state.save(update_fields=["encrypted_secret", "setup_expires_at", "last_step", "failed_attempts", "locked_until"])
    if error:
        raise error
    uri = "otpauth://totp/" + quote("CommerceHub:" + user.email, safe="") + "?" + urlencode({
        "secret": secret, "issuer": "CommerceHub", "algorithm": "SHA1", "digits": 6, "period": 30,
    })
    return {"secret": secret, "otpauth_uri": uri}


def enable(request, code):
    error = None
    with transaction.atomic():
        state = MultiFactorState.objects.select_for_update().filter(user=request.user).first()
        now = timezone.now()
        if not state or state.enabled or not state.setup_expires_at or state.setup_expires_at <= now:
            error = MFAError("Start authenticator setup again.")
        elif _locked(state, now):
            error = MFAError(LOCK_ERROR, 429)
        elif not _verify(state, code, allow_recovery=False):
            error = _fail(state, now)
        else:
            codes, hashes = _recovery_codes()
            state.enabled = True
            state.generation = secrets.token_hex(32)
            state.recovery_hashes = hashes
            state.setup_expires_at = None
            state.failed_attempts = 0
            state.locked_until = None
            state.save()
    if error:
        raise error
    request.session.cycle_key()
    _set_generation(request, state)
    return {"enabled": True, "recovery_codes": codes}


def disable(request, password, code):
    error = None
    with transaction.atomic():
        state = MultiFactorState.objects.select_for_update().filter(user=request.user, enabled=True).first()
        now = timezone.now()
        if not state:
            error = MFAError("Two-step verification is not enabled.")
        elif _locked(state, now):
            error = MFAError(LOCK_ERROR, 429)
        elif not isinstance(password, str) or not request.user.check_password(password) or not _verify(state, code, allow_recovery=True):
            error = _fail(state, now)
        else:
            state.enabled = False
            state.encrypted_secret = ""
            state.recovery_hashes = []
            state.last_step = -1
            state.setup_expires_at = None
            # Invalidate old sessions even once MFA is disabled.
            state.generation = secrets.token_hex(32)
            state.failed_attempts = 0
            state.locked_until = None
            state.save()
    if error:
        raise error
    request.session.cycle_key()
    _set_generation(request, state)
    return {"enabled": False}
