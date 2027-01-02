from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse


class AdminSignInTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_user(
            email="admin@example.test", username="admin", password="Synthetic-Admin-982!",
            role=User.Role.ADMIN, is_staff=False,
        )
        self.customer = User.objects.create_user(
            email="customer@example.test", username="customer", password="Synthetic-Cust-982!",
            role=User.Role.CUSTOMER,
        )
        self.inactive = User.objects.create_user(
            email="inactive@example.test", username="inactive", password="Synthetic-Admin-982!",
            role=User.Role.ADMIN, is_active=False,
        )
        self.url = reverse("admin-ui")

    def test_guest_sees_dedicated_form_and_store_has_admin_link(self):
        response = self.client.get(self.url)
        self.assertTemplateUsed(response, "frontend/admin_login.html")
        self.assertContains(response, "Admin sign in")
        self.assertNotContains(response, "id=\"dashboard\"")
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(response.headers["Referrer-Policy"], "same-origin")
        self.assertContains(self.client.get("/"), 'href="/admin-ui/"')

    def test_rejects_wrong_password_customer_and_inactive_admin(self):
        for email, password in [
            (self.admin.email, "wrong"),
            (self.customer.email, "Synthetic-Cust-982!"),
            (self.inactive.email, "Synthetic-Admin-982!"),
        ]:
            response = self.client.post(self.url, {"email": email, "password": password})
            self.assertTemplateUsed(response, "frontend/admin_login.html")
            self.assertContains(response, "Unable to sign in.")
            self.assertNotIn("_auth_user_id", self.client.session)
        self.client.force_login(self.customer)
        self.assertTemplateUsed(self.client.get(self.url), "frontend/admin_login.html")
        self.assertEqual(self.client.get("/api/admin/dashboard/").status_code, 403)

    def test_role_based_admin_login_and_post_only_logout_with_csrf(self):
        client = Client(enforce_csrf_checks=True)
        self.assertEqual(client.post(self.url, {"email": self.admin.email, "password": "Synthetic-Admin-982!"}).status_code, 403)
        client.get(self.url)
        response = client.post(self.url, {"email": self.admin.email, "password": "Synthetic-Admin-982!", "next": "https://invalid.example", "csrfmiddlewaretoken": client.cookies["csrftoken"].value})
        self.assertRedirects(response, self.url)
        self.assertTemplateUsed(client.get(self.url), "frontend/admin.html")
        self.assertRedirects(client.get("/"), self.url, fetch_redirect_response=False)
        self.assertEqual(client.get("/api/admin/dashboard/").status_code, 200)
        logout_url = reverse("admin-logout")
        self.assertEqual(client.get(logout_url).status_code, 405)
        self.assertEqual(client.post(logout_url).status_code, 403)
        self.assertRedirects(client.post(logout_url, {"csrfmiddlewaretoken": client.cookies["csrftoken"].value}), self.url)
        self.assertTemplateUsed(client.get(self.url), "frontend/admin_login.html")
        self.assertEqual(client.get("/api/admin/dashboard/").status_code, 403)

    def test_admin_mfa_requires_second_factor_before_dashboard(self):
        from accounts.mfa import begin_setup, totp_code, _counter
        from accounts.models import MultiFactorState
        from django.test import RequestFactory
        import time
        client = Client()
        client.force_login(self.admin)
        data = client.post("/api/auth/mfa/setup/", {"password": "Synthetic-Admin-982!"}, content_type="application/json").json()
        self.assertIn("secret", data)
        # Enrollment consumes the current authenticator step, so sign in with recovery.
        code = totp_code(data["secret"], _counter())
        result = client.post("/api/auth/mfa/enable/", {"code": code}, content_type="application/json")
        self.assertEqual(result.status_code, 200)
        recovery = result.json()["recovery_codes"][0]
        client.post(reverse("admin-logout"))
        response = client.post(self.url, {"email": self.admin.email, "password": "Synthetic-Admin-982!"})
        self.assertContains(response, "Two-step verification")
        self.assertNotContains(response, "id=\"dashboard\"")
        self.assertNotIn("_auth_user_id", client.session)
        self.assertEqual(client.get("/api/admin/dashboard/").status_code, 403)
        self.assertRedirects(client.post(self.url, {"stage": "mfa", "code": recovery}), self.url)
        self.assertEqual(client.get("/api/admin/dashboard/").status_code, 200)


class PasswordFieldLayoutTests(TestCase):
    def test_public_password_controls_have_fixed_independent_grid_cell(self):
        for url in ("/", reverse("admin-ui")):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "grid-template-columns:minmax(0,1fr) 46px")
            self.assertContains(response, ".password-field>button.password-toggle")
            self.assertContains(response, ".password-field>input[data-password-toggle]")
            self.assertContains(response, "width:46px;min-width:46px;max-width:46px")
            self.assertContains(response, 'toggle.type="button"')
            self.assertContains(response, 'toggle.setAttribute("aria-controls",input.id)')
            self.assertContains(response, 'toggle.setAttribute("aria-pressed",String(visible))')
        # Full-width submit styling must never apply to the eye control.
        admin = self.client.get(reverse("admin-ui"))
        self.assertContains(admin, '.admin-auth-form button[type="submit"]{width:100%')
        self.assertNotContains(admin, '.admin-auth-form button{width:100%')

    def test_administrator_security_passwords_use_separate_explicit_labels(self):
        User = get_user_model()
        admin = User.objects.create_user(email="synthetic-layout@example.test", username="layoutadmin",
            password="SyntheticLayout!123", role=User.Role.SUPER_ADMIN)
        self.client.force_login(admin)
        page = self.client.get(reverse("admin-ui"))
        for field in ("staffPassword", "securityPassword", "mfaDisablePassword"):
            self.assertContains(page, f'for="{field}"')
            self.assertContains(page, f'id="{field}" type="password"')
