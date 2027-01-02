import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from uuid import uuid4

from django.db import connections, connection
from django.test import Client, TransactionTestCase, override_settings
from django.urls import path
from django.utils import timezone

from .mail_relay_claim import allow_reset_attempt, claim_mail_relay, stage_request
from .models import MailRelayRequest, RelayResetRate

urlpatterns = [path("internal/mail-relay/claim/", claim_mail_relay)]
TOKEN = "synthetic-test-only-claim-token-123456"


@override_settings(ROOT_URLCONF=__name__, RELAY_CLAIM_TOKEN=TOKEN, MAIL_RELAY_ENABLED=True)
class RelayClaimTests(TransactionTestCase):
    def stage(self):
        request_id = uuid4()
        exact_content = b'{"test":"synthetic only"}'
        expires_at = int(timezone.now().timestamp()) + 100
        stage_request(request_id, exact_content, expires_at)
        return {"requestId": str(request_id), "bodySha256": hashlib.sha256(exact_content).hexdigest()}

    def claim(self, body, token=TOKEN):
        return Client(enforce_csrf_checks=True).post(
            "/internal/mail-relay/claim/", body,
            content_type="application/json", HTTP_AUTHORIZATION=f"Bearer {token}",
        )

    def test_exact_digest_one_time_and_no_content(self):
        data = self.stage()
        row = MailRelayRequest.objects.get()
        self.assertEqual({f.name for f in row._meta.fields}, {"request_id", "body_sha256", "expires_at", "claimed_at"})
        self.assertEqual(self.claim({**data, "bodySha256": "0" * 64}).status_code, 404)
        self.assertEqual(self.claim(data, "wrong").status_code, 401)
        self.assertIsNone(MailRelayRequest.objects.get().claimed_at)
        response = self.claim(data)
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b"")
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(self.claim(data).status_code, 409)
        self.assertIsNotNone(MailRelayRequest.objects.get().claimed_at)

    def test_expired_and_nonexistent_identical_denial(self):
        data = self.stage()
        MailRelayRequest.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        expired = self.claim(data)
        absent = self.claim({**data, "requestId": str(uuid4())})
        self.assertEqual((expired.status_code, expired.content), (404, b""))
        self.assertEqual((absent.status_code, absent.content), (404, b""))
        self.assertIsNone(MailRelayRequest.objects.get().claimed_at)

    def test_malformed_bounded_and_wrong_method(self):
        data = self.stage()
        for request in (
            "garbage",
            json.dumps(data) * 50,
            json.dumps({**data, "bodySha256": "A" * 64}),
            json.dumps({**data, "requestId": data["requestId"].upper()}),
            json.dumps({**data, "expires_at": 100}),
            '{"requestId":"a","requestId":"a","bodySha256":"b"}',
            "[]",
        ):
            self.assertEqual(self.claim(request).status_code, 400)
        self.assertEqual(Client().get("/internal/mail-relay/claim/").status_code, 405)
        with override_settings(RELAY_CLAIM_TOKEN=""):
            self.assertEqual(self.claim(data).status_code, 401)
        with override_settings(MAIL_RELAY_ENABLED=False):
            self.assertEqual(self.claim(data).status_code, 401)
        self.assertIsNone(MailRelayRequest.objects.get().claimed_at)

    def test_stage_rejects_invalid_expiry_and_purges_expired(self):
        with self.assertRaises(ValueError):
            stage_request(uuid4(), b"test", int(timezone.now().timestamp()) + 121)
        with self.assertRaises(ValueError):
            stage_request(uuid4(), b"test", int(timezone.now().timestamp()) - 1)
        self.stage()
        MailRelayRequest.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.stage()
        self.assertEqual(MailRelayRequest.objects.count(), 1)

    def test_simultaneous_claim_only_one_succeeds(self):
        self.assertEqual(connection.vendor, "postgresql")
        data = self.stage()
        barrier = Barrier(2)

        def attempt():
            try:
                barrier.wait(timeout=10)
                return self.claim(data).status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            responses = [executor.submit(attempt) for _ in range(2)]
            self.assertEqual(sorted(f.result(timeout=15) for f in responses), [204, 409])

    def test_reset_quota_normalizes_and_caps_global_attempts(self):
        for _ in range(3):
            self.assertTrue(allow_reset_attempt(" USER@EXAMPLE.TEST "))
        self.assertFalse(allow_reset_attempt("user@example.test"))
        for i in range(57):
            self.assertTrue(allow_reset_attempt(f"other{i}@example.test"))
        self.assertFalse(allow_reset_attempt("extra@example.test"))
        self.assertTrue(all(len(key) == 64 for key in RelayResetRate.objects.values_list("key", flat=True)))

    def test_reset_quota_serializes_concurrent_attempts(self):
        self.assertEqual(connection.vendor, "postgresql")
        barrier = Barrier(4)

        def attempt():
            try:
                barrier.wait(timeout=10)
                return allow_reset_attempt("parallel@example.test")
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=4) as executor:
            responses = [executor.submit(attempt) for _ in range(4)]
            self.assertEqual(sorted(f.result(timeout=15) for f in responses), [False, True, True, True])
