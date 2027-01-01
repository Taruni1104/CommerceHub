import json
from unittest.mock import patch, MagicMock
from django.core import mail
from django.test import TestCase, override_settings
from rest_framework.test import APIClient
from accounts.models import User

@override_settings(EMAIL_BACKEND="accounts.email_backend.ResendEmailBackend", RESEND_API_KEY="test-only",
                   DEFAULT_FROM_EMAIL="verified@example.test", EMAIL_PUBLIC_ORIGIN="https://commerce.example.test")
class TransactionalEmailTests(TestCase):
    def setUp(self):
        User.objects.create_user(username="resetuser",email="reset@example.test",password="StrongPass!123")

    def test_reset_uses_trusted_origin_and_fragment_not_public_response(self):
        with patch("accounts.email_backend.urlopen") as provider:
            provider.return_value.__enter__.return_value.read.return_value=b'{"id":"test-message-id"}'
            response=APIClient().post("/api/auth/password/reset/",{"email":"reset@example.test"},format="json")
            self.assertEqual(response.status_code,200)
            request=provider.call_args.args[0]
            payload=json.loads(request.data)
        self.assertEqual(payload["to"],["reset@example.test"])
        self.assertIn("https://commerce.example.test/#uid=",payload["text"])
        self.assertIn("&token=",payload["text"])
        self.assertNotIn("token=",str(response.data))
        self.assertNotIn("test-only",str(response.data))

    def test_provider_failure_does_not_expose_account_or_reset_token(self):
        with patch("accounts.email_backend.urlopen",side_effect=OSError("private-provider-details")):
            with self.assertLogs("accounts.views",level="WARNING") as logs:
                known=APIClient().post("/api/auth/password/reset/",{"email":"reset@example.test"},format="json")
        missing=APIClient().post("/api/auth/password/reset/",{"email":"missing@example.test"},format="json")
        self.assertEqual(known.status_code,200)
        self.assertEqual(known.data,missing.data)
        self.assertNotIn("private-provider-details",str(logs.output))
        self.assertNotIn("token=",str(logs.output))
