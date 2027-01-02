from django.conf import settings
from urllib.parse import urlparse
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.forms import PasswordResetForm
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
import logging
from django.contrib.auth.tokens import default_token_generator
from django.utils.http import urlsafe_base64_decode
from django.utils.encoding import force_str
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.cache import never_cache
from django.db import transaction, IntegrityError
from rest_framework import status, viewsets, serializers
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import OpenApiParameter, OpenApiTypes, extend_schema

from .models import User, UserAddress
from .address_identity import ADDRESS_FIELDS, address_identity, identity_for_address
from .postal_lookup import lookup_localities, SOURCE
from .mfa import begin_login, clear_challenge
from common.permissions import IsCustomer, IsCommerceUser, has_commerce_role
from .serializers import (
    AddressSerializer,
    LoginSerializer,
    PasswordChangeSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
    RegistrationSerializer,
    ProfileSerializer,
    UserSerializer,
)


@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
class RegisterView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(request=RegistrationSerializer, responses={201: UserSerializer})
    def post(self, request):
        serializer = RegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)


@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
@method_decorator(never_cache, name='dispatch')
@method_decorator(csrf_protect, name='dispatch')
class LoginView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(request=LoginSerializer, responses={200: UserSerializer, 202: OpenApiTypes.OBJECT})
    def post(self, request):
        clear_challenge(request)
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = authenticate(
            request,
            email=serializer.validated_data["email"].lower(),
            password=serializer.validated_data["password"],
        )
        if not has_commerce_role(user, "customer", "admin", "super_admin"):
            return Response(
                {"detail": "We couldn’t sign you in. Check your email and password, or create an account if you’re new."},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        if begin_login(request, user):
            return Response({"mfa_required": True, "detail": "Enter your authenticator or recovery code."}, status=202)
        return Response(UserSerializer(user).data)


@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
class LogoutView(APIView):
    permission_classes = [IsCommerceUser]

    def post(self, request):
        logout(request)
        return Response({"detail": "Logged out."})


@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
class ProfileView(APIView):
    permission_classes = [IsCommerceUser]

    def get(self, request):
        return Response(UserSerializer(request.user).data)

    @transaction.atomic
    def patch(self, request):
        user_serializer = UserSerializer(request.user, data=request.data, partial=True)
        user_serializer.is_valid(raise_exception=True)
        user_serializer.save()
        from .models import UserProfile
        profile, _ = UserProfile.objects.get_or_create(user=request.user)
        profile_serializer = ProfileSerializer(profile, data=request.data, partial=True)
        profile_serializer.is_valid(raise_exception=True)
        profile_serializer.save()
        return Response(UserSerializer(request.user).data)


@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
class PasswordChangeView(APIView):
    permission_classes = [IsCommerceUser]

    def post(self, request):
        serializer = PasswordChangeSerializer(
            data=request.data,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)
        if not request.user.check_password(serializer.validated_data["old_password"]):
            return Response(
                {"old_password": ["Current password is incorrect."]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        request.user.set_password(serializer.validated_data["new_password"])
        request.user.save(update_fields=["password"])
        return Response({"detail": "Password changed."})


class SafePasswordResetForm(PasswordResetForm):
    def send_mail(self, subject_template_name, email_template_name, context, from_email, to_email, html_email_template_name=None):
        subject = "".join(render_to_string(subject_template_name, context).splitlines())
        body = render_to_string(email_template_name, context)
        try:
            if settings.MAIL_RELAY_ENABLED:
                from .mail_relay import send_password_reset
                send_password_reset(context["user"], context["uid"], context["token"], to_email)
            else:
                EmailMultiAlternatives(subject, body, from_email, [to_email]).send()
        except Exception:
            # Never include provider response, credentials, recipient address or token in application logs.
            logging.getLogger(__name__).warning("Password reset email provider unavailable.")


@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
class PasswordResetRequestView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if settings.MAIL_RELAY_ENABLED:
            from .mail_relay_claim import allow_reset_attempt
            if not allow_reset_attempt(serializer.validated_data["email"]):
                return Response({"detail": "If the email exists, a reset link will be sent when email delivery is available."})
        form = SafePasswordResetForm({"email": serializer.validated_data["email"]})
        if form.is_valid() and (settings.DEBUG or settings.EMAIL_PUBLIC_ORIGIN):
            form.save(
                request=request,
                domain_override=urlparse(settings.EMAIL_PUBLIC_ORIGIN).netloc if settings.EMAIL_PUBLIC_ORIGIN else None,
                use_https=True if settings.EMAIL_PUBLIC_ORIGIN.startswith("https://") else request.is_secure(),
                email_template_name="registration/password_reset_email.html",
            )
        return Response({"detail": "If the email exists, a reset link will be sent when email delivery is available."})


@extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            user_id = force_str(urlsafe_base64_decode(serializer.validated_data["uid"]))
            user = User.objects.get(pk=user_id)
        except (User.DoesNotExist, ValueError, TypeError, OverflowError):
            return Response(
                {"detail": "Invalid reset link."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not default_token_generator.check_token(
            user,
            serializer.validated_data["token"],
        ):
            return Response(
                {"detail": "Invalid reset link."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        user.set_password(serializer.validated_data["new_password"])
        user.save(update_fields=["password"])
        return Response({"detail": "Password reset."})


@extend_schema(parameters=[
    OpenApiParameter(name="id", type=int, location=OpenApiParameter.PATH)
])
class AddressViewSet(viewsets.ModelViewSet):
    serializer_class = AddressSerializer
    permission_classes = [IsCustomer]
    lookup_field = "id"
    lookup_url_kwarg = "id"

    DUPLICATE_DETAIL = "This address is already saved. Choose the existing address instead."

    def get_queryset(self):
        queryset = UserAddress.objects.filter(user=self.request.user)
        if self.action == "list":
            # Preserve legacy duplicate rows and their IDs, but offer one coherent
            # choice per actual address. If the preferred row is removed, the
            # next equivalent historical row becomes visible automatically.
            unique_ids = []
            seen = set()
            for address in queryset:
                key = identity_for_address(address)
                if key not in seen:
                    unique_ids.append(address.pk)
                    seen.add(key)
            return queryset.filter(pk__in=unique_ids)
        return queryset

    def _duplicate(self, serializer):
        fields = {key: serializer.validated_data.get(key, getattr(serializer.instance, key, ""))
                  for key in ADDRESS_FIELDS}
        identity = address_identity(fields)
        existing = UserAddress.objects.filter(user=self.request.user)
        if serializer.instance:
            existing = existing.exclude(pk=serializer.instance.pk)
        return any(identity_for_address(address) == identity for address in existing)

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        # Lock the owning account so racing writes serialize even when there
        # are no existing addresses. The DB constraint is a second safeguard.
        User.objects.select_for_update().get(pk=request.user.pk)
        return super().create(request, *args, **kwargs)

    @transaction.atomic
    def update(self, request, *args, **kwargs):
        User.objects.select_for_update().get(pk=request.user.pk)
        return super().update(request, *args, **kwargs)

    def perform_create(self, serializer):
        if self._duplicate(serializer):
            raise serializers.ValidationError({"detail": self.DUPLICATE_DETAIL})
        try:
            with transaction.atomic():
                serializer.save(user=self.request.user)
        except IntegrityError as exc:
            raise serializers.ValidationError({"detail": self.DUPLICATE_DETAIL}) from exc

    def perform_update(self, serializer):
        if self._duplicate(serializer):
            raise serializers.ValidationError({"detail": self.DUPLICATE_DETAIL})
        try:
            with transaction.atomic():
                serializer.save()
        except IntegrityError as exc:
            raise serializers.ValidationError({"detail": self.DUPLICATE_DETAIL}) from exc


class AddressLocalityLookup(APIView):
    """Bounded, local public-directory search available to authenticated customers."""
    permission_classes = [IsCustomer]

    @extend_schema(parameters=[OpenApiParameter(
        name="q", type=str, required=True, description="Postal locality, district or PIN (2–80 characters)"
    )], responses=OpenApiTypes.OBJECT)
    def get(self, request):
        query = request.query_params.get("q", "").strip()
        if len(query) > 80:
            return Response({"detail": "Search using up to 80 characters."}, status=400)
        try:
            results = lookup_localities(query)
        except (OSError, ValueError):
            return Response({"results": [], "source": SOURCE,
                             "manual_entry_allowed": True, "lookup_available": False})
        return Response({"results": results, "source": SOURCE,
                         "manual_entry_allowed": True, "lookup_available": True})


from rest_framework import filters, mixins
from common.permissions import IsAdminOrSuperAdmin
from .serializers import CustomerManagementSerializer


class CustomerManagementViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin,
                                mixins.UpdateModelMixin, viewsets.GenericViewSet):
    """Admin may deactivate/reactivate customers, never promote or edit another admin."""
    permission_classes = [IsAdminOrSuperAdmin]
    serializer_class = CustomerManagementSerializer
    queryset = User.objects.filter(role=User.Role.CUSTOMER).order_by("id")
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["username", "email", "first_name", "last_name"]
    ordering_fields = ["id", "username", "is_active"]
    http_method_names = ["get", "patch", "head", "options"]
