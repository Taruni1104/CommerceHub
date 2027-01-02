from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, Client
from rest_framework.test import APIClient

from .mfa import totp_code
from .models import MultiFactorState


class MultiFactorTests(TestCase):
    password = "Synthetic-Strong-Password!730"
    step = 61000000

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            email="mfa@example.test", username="mfa", password=self.password,
        )
        self.login_data = {"email": self.user.email, "password": self.password}
        self.client = APIClient()
        self.counter = patch("accounts.mfa._counter", return_value=self.step)
        self.mock_counter = self.counter.start()
        self.addCleanup(self.counter.stop)

    def enroll(self):
        self.assertEqual(self.client.post("/api/auth/login/", self.login_data, format="json").status_code, 200)
        setup = self.client.post("/api/auth/mfa/setup/", {"password": self.password}, format="json")
        self.assertEqual(setup.status_code, 200)
        self.assertIn("no-store", setup["Cache-Control"])
        secret = setup.json()["secret"]
        self.assertTrue(setup.json()["otpauth_uri"].startswith("otpauth://totp/"))
        state = MultiFactorState.objects.get(user=self.user)
        self.assertNotIn(secret, state.encrypted_secret)
        self.assertFalse(state.enabled)
        enabled = self.client.post("/api/auth/mfa/enable/", {"code": totp_code(secret, self.step)}, format="json")
        self.assertEqual(enabled.status_code, 200, enabled.data)
        self.assertIn("no-store", enabled["Cache-Control"])
        codes = enabled.json()["recovery_codes"]
        self.assertEqual(len(codes), 8)
        self.assertEqual(len(set(codes)), 8)
        state.refresh_from_db()
        self.assertTrue(state.enabled)
        self.assertNotIn(codes[0].replace("-", ""), state.recovery_hashes)
        self.assertEqual(self.client.get("/api/auth/mfa/status/").json(), {"enabled": True})
        return secret, codes

    def challenge(self, client):
        result = client.post("/api/auth/login/", self.login_data, format="json")
        self.assertEqual(result.status_code, 202)
        self.assertTrue(result.json()["mfa_required"])
        self.assertNotIn("_auth_user_id", client.session)
        self.assertEqual(client.get("/api/auth/profile/").status_code, 403)

    def test_rfc6238_known_vector_and_opt_in(self):
        # RFC 6238 HMAC-SHA1 test vector at timestamp 59 -> 94287082;
        # six-digit dynamic truncation is the final six digits.
        import base64
        secret = base64.b32encode(b"12345678901234567890").decode()
        self.assertEqual(totp_code(secret, 1), "287082")
        self.assertEqual(self.client.post("/api/auth/login/", self.login_data, format="json").status_code, 200)
        self.assertEqual(self.client.get("/api/auth/mfa/status/").json(), {"enabled": False})

    def test_enrollment_replay_and_preexisting_sessions(self):
        old = APIClient()
        old.post("/api/auth/login/", self.login_data, format="json")
        secret, _ = self.enroll()
        self.assertEqual(old.get("/api/auth/profile/").status_code, 403)
        fresh = APIClient()
        self.challenge(fresh)
        # The enrollment TOTP was already consumed, even in another session.
        self.assertEqual(fresh.post("/api/auth/mfa/login/", {"code": totp_code(secret, self.step)}, format="json").status_code, 400)
        self.mock_counter.return_value = self.step + 1
        verified = fresh.post("/api/auth/mfa/login/", {"code": totp_code(secret, self.step + 1)}, format="json")
        self.assertEqual(verified.status_code, 200)
        self.assertEqual(fresh.get("/api/auth/profile/").status_code, 200)
        attack = APIClient()
        self.challenge(attack)
        self.assertEqual(attack.post("/api/auth/mfa/login/", {"code": totp_code(secret, self.step + 1)}, format="json").status_code, 400)
        self.assertEqual(attack.get("/api/auth/profile/").status_code, 403)

    def test_recovery_single_use_disable_invalidates_old_sessions(self):
        secret, codes = self.enroll()
        other = APIClient()
        self.challenge(other)
        self.assertEqual(other.post("/api/auth/mfa/login/", {"code": codes[0]}, format="json").status_code, 200)
        fresh = APIClient()
        self.challenge(fresh)
        self.assertEqual(fresh.post("/api/auth/mfa/login/", {"code": codes[0]}, format="json").status_code, 400)
        self.assertEqual(fresh.post("/api/auth/mfa/login/", {"code": codes[1]}, format="json").status_code, 200)
        response = self.client.post("/api/auth/mfa/disable/", {"password": self.password, "code": codes[2]}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(other.get("/api/auth/profile/").status_code, 403)
        state = MultiFactorState.objects.get(user=self.user)
        self.assertFalse(state.enabled)
        self.assertEqual(state.recovery_hashes, [])
        self.assertEqual(state.encrypted_secret, "")
        self.assertEqual(self.client.get("/api/auth/profile/").status_code, 200)
        self.assertEqual(APIClient().post("/api/auth/login/", self.login_data, format="json").status_code, 200)

    def test_global_rate_limit_and_challenge_required(self):
        secret, _ = self.enroll()
        self.mock_counter.return_value = self.step + 1
        self.assertEqual(APIClient().post("/api/auth/mfa/login/", {"code": totp_code(secret, self.step + 1)}, format="json").status_code, 401)
        for index in range(5):
            attacker = APIClient()
            self.challenge(attacker)
            result = attacker.post("/api/auth/mfa/login/", {"code": "not-a-code"}, format="json")
            self.assertEqual(result.status_code, 429 if index == 4 else 400)
        valid = APIClient()
        self.challenge(valid)
        self.assertEqual(valid.post("/api/auth/mfa/login/", {"code": totp_code(secret, self.step + 1)}, format="json").status_code, 429)

    def test_password_required_and_native_login_cannot_bypass(self):
        self.client.post("/api/auth/login/", self.login_data, format="json")
        response = self.client.post("/api/auth/mfa/setup/", {"password": "wrong"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertNotIn("secret", response.json())
        self.assertEqual(APIClient().post("/api/auth/mfa/setup/", {"password": self.password}, format="json").status_code, 403)
        self.enroll()
        native = Client()
        self.assertRedirects(native.get("/admin/login/"), "/admin-ui/", fetch_redirect_response=False)
        native.force_login(self.user)
        self.assertEqual(native.get("/api/auth/profile/").status_code, 403)

    def test_challenge_expiry_and_password_change_invalidates_challenge(self):
        secret, _ = self.enroll()
        fresh = APIClient()
        self.challenge(fresh)
        from .mfa import CHALLENGE_KEY
        session = fresh.session
        challenge = session[CHALLENGE_KEY]
        challenge["issued"] -= 301
        session[CHALLENGE_KEY] = challenge
        session.save()
        self.mock_counter.return_value = self.step + 1
        self.assertEqual(fresh.post("/api/auth/mfa/login/", {"code": totp_code(secret, self.step + 1)}, format="json").status_code, 401)
        self.challenge(fresh)
        self.user.set_password("Synthetic-New-Password!731")
        self.user.save(update_fields=["password"])
        self.assertEqual(fresh.post("/api/auth/mfa/login/", {"code": totp_code(secret, self.step + 1)}, format="json").status_code, 401)

    def test_native_admin_challenge_scope_and_verified_session(self):
        self.user.role = "admin"
        self.user.save(update_fields=["role"])
        secret, codes = self.enroll()
        browser = Client(enforce_csrf_checks=True)
        browser.get("/admin-ui/")
        csrf = browser.cookies["csrftoken"].value
        response = browser.post("/admin-ui/", {**self.login_data, "csrfmiddlewaretoken": csrf}, HTTP_ORIGIN="http://testserver")
        self.assertContains(response, "Two-step verification")
        self.assertNotIn("_auth_user_id", browser.session)
        self.assertEqual(browser.get("/api/admin/dashboard/").status_code, 403)
        # A password challenge for the admin UI must not be accepted by the API's challenge endpoint.
        wrong_scope = browser.post("/api/auth/mfa/login/", {"code": codes[0], "csrfmiddlewaretoken": csrf}, HTTP_ORIGIN="http://testserver")
        self.assertEqual(wrong_scope.status_code, 401)
        response = browser.post("/admin-ui/", {**self.login_data, "csrfmiddlewaretoken": csrf}, HTTP_ORIGIN="http://testserver")
        self.assertContains(response, "Two-step verification")
        response = browser.post("/admin-ui/", {"stage": "mfa", "code": codes[0], "csrfmiddlewaretoken": csrf}, HTTP_ORIGIN="http://testserver")
        self.assertRedirects(response, "/admin-ui/", fetch_redirect_response=False)
        self.assertEqual(browser.get("/api/admin/dashboard/").status_code, 200)
        csrf = browser.cookies["csrftoken"].value
        response = browser.post("/admin-ui/logout/", {"csrfmiddlewaretoken": csrf}, HTTP_ORIGIN="http://testserver")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(browser.get("/api/admin/dashboard/").status_code, 403)
