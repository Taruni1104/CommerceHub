from django.contrib.auth.tokens import default_token_generator
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework.test import APIClient, APIRequestFactory, APITestCase

from common.permissions import IsAdminOrSuperAdmin, IsSuperAdmin

from .models import User, UserAddress, UserProfile


class AuthenticationTests(APITestCase):
    def setUp(self):
        self.client = APIClient()

    def test_registration_creates_customer_and_profile(self):
        response = self.client.post(
            "/api/auth/register/",
            {
                "email": "new@example.com",
                "username": "newcustomer",
                "password": "StrongPass!123",
                "first_name": "New",
                "last_name": "Customer",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        user = User.objects.get(email="new@example.com")
        self.assertEqual(user.role, User.Role.CUSTOMER)
        self.assertTrue(UserProfile.objects.filter(user=user).exists())

    def test_login_logout_and_invalid_credentials(self):
        User.objects.create_user(
            username="loginuser",
            email="login@example.com",
            password="StrongPass!123",
        )
        response = self.client.post(
            "/api/auth/login/",
            {"email": "login@example.com", "password": "StrongPass!123"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("_auth_user_id", self.client.session)
        logout_response = self.client.post("/api/auth/logout/", {}, format="json")
        self.assertEqual(logout_response.status_code, 200)
        invalid_response = self.client.post(
            "/api/auth/login/",
            {"email": "login@example.com", "password": "wrong"},
            format="json",
        )
        self.assertEqual(invalid_response.status_code, 401)

    def test_password_change_and_reset_confirm(self):
        user = User.objects.create_user(
            username="resetuser",
            email="reset@example.com",
            password="OldPass!123",
        )
        self.client.force_authenticate(user=user)
        change_response = self.client.post(
            "/api/auth/password/change/",
            {"old_password": "OldPass!123", "new_password": "NewPass!123"},
            format="json",
        )
        self.assertEqual(change_response.status_code, 200)
        user.refresh_from_db()
        self.assertTrue(user.check_password("NewPass!123"))

        uid = urlsafe_base64_encode(force_bytes(user.pk))
        token = default_token_generator.make_token(user)
        reset_response = self.client.post(
            "/api/auth/password/reset/confirm/",
            {"uid": uid, "token": token, "new_password": "ResetPass!123"},
            format="json",
        )
        self.assertEqual(reset_response.status_code, 200)
        user.refresh_from_db()
        self.assertTrue(user.check_password("ResetPass!123"))

    def test_password_reset_request_does_not_disclose_account_existence(self):
        response = self.client.post(
            "/api/auth/password/reset/",
            {"email": "missing@example.com"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("If the email exists", response.data["detail"])

    def test_profile_get_and_patch_updates_current_user_only(self):
        user = User.objects.create_user(
            username="profileuser",
            email="profile@example.com",
            password="StrongPass!123",
        )
        UserProfile.objects.create(user=user)
        self.client.force_authenticate(user=user)
        get_response = self.client.get("/api/auth/profile/")
        self.assertEqual(get_response.status_code, 200)
        self.assertEqual(get_response.data["email"], "profile@example.com")
        patch_response = self.client.patch(
            "/api/auth/profile/",
            {"first_name": "Updated", "phone": "1234567890"},
            format="json",
        )
        self.assertEqual(patch_response.status_code, 200)
        user.refresh_from_db()
        user.profile.refresh_from_db()
        self.assertEqual(user.first_name, "Updated")
        self.assertEqual(user.profile.phone, "1234567890")


class AddressIsolationTests(APITestCase):
    def setUp(self):
        self.user_one = User.objects.create_user(
            username="one",
            email="one@example.com",
            password="StrongPass!123",
        )
        self.user_two = User.objects.create_user(
            username="two",
            email="two@example.com",
            password="StrongPass!123",
        )
        self.address_one = UserAddress.objects.create(
            user=self.user_one,
            line1="1 First Street",
            city="One City",
            state="One State",
            postal_code="10001",
            country="One Country",
        )
        self.address_two = UserAddress.objects.create(
            user=self.user_two,
            line1="2 Second Street",
            city="Two City",
            state="Two State",
            postal_code="20002",
            country="Two Country",
        )
        self.client = APIClient()

    def test_customer_can_access_only_own_addresses(self):
        self.client.force_authenticate(user=self.user_one)
        list_response = self.client.get("/api/auth/addresses/")
        self.assertEqual(list_response.status_code, 200)
        self.assertEqual([item["id"] for item in list_response.data["results"]], [self.address_one.id])
        forbidden_detail = self.client.get(f"/api/auth/addresses/{self.address_two.id}/")
        self.assertEqual(forbidden_detail.status_code, 404)

    def test_customer_cannot_create_address_for_another_user(self):
        self.client.force_authenticate(user=self.user_one)
        response = self.client.post(
            "/api/auth/addresses/",
            {
                "user": self.user_two.id,
                "line1": "Injected",
                "city": "City",
                "state": "State",
                "postal_code": "12345",
                "country": "Country",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        address = UserAddress.objects.get(line1="Injected")
        self.assertEqual(address.user, self.user_one)


class PermissionTests(APITestCase):
    def test_admin_permission_accepts_admin_and_super_admin_only(self):
        factory = APIRequestFactory()
        customer = User(role=User.Role.CUSTOMER, email="customer@example.com")
        admin = User(role=User.Role.ADMIN, email="admin@example.com")
        super_admin = User(role=User.Role.SUPER_ADMIN, email="super@example.com")
        permission = IsAdminOrSuperAdmin()
        super_permission = IsSuperAdmin()

        for user, expected in ((customer, False), (admin, True), (super_admin, True)):
            request = factory.get("/")
            request.user = user
            self.assertEqual(permission.has_permission(request, None), expected)

        for user, expected in ((customer, False), (admin, False), (super_admin, True)):
            request = factory.get("/")
            request.user = user
            self.assertEqual(super_permission.has_permission(request, None), expected)
