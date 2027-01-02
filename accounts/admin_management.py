"""Super-admin-only management of ordinary administrators, without role escalation."""
from django.contrib.auth.password_validation import validate_password
from django.db import IntegrityError, transaction
from rest_framework import filters, mixins, serializers, viewsets
from rest_framework.exceptions import ValidationError

from common.permissions import IsSuperAdmin
from .models import User, UserProfile


class AdministratorCreateSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, trim_whitespace=False)
    role = serializers.CharField(read_only=True)

    class Meta:
        model = User
        fields = ("id", "email", "username", "password", "first_name", "last_name", "role", "is_active")
        read_only_fields = ("id", "role", "is_active")

    def validate_email(self, value):
        value = value.strip().lower()
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("This email is already registered.")
        return value

    def validate(self, attrs):
        if any(key in self.initial_data for key in ("role", "is_staff", "is_superuser", "groups", "user_permissions")):
            raise serializers.ValidationError("Role and privilege fields are managed by the server.")
        candidate = User(email=attrs.get("email", ""), username=attrs.get("username", ""))
        validate_password(attrs["password"], candidate)
        return attrs

    def create(self, validated_data):
        try:
            with transaction.atomic():
                user = User.objects.create_user(role=User.Role.ADMIN, is_staff=False,
                                                is_superuser=False, **validated_data)
                UserProfile.objects.create(user=user)
                return user
        except IntegrityError as exc:
            raise ValidationError("Email or username is already registered.") from exc


class AdministratorManagementSerializer(serializers.ModelSerializer):
    role = serializers.CharField(read_only=True)

    class Meta:
        model = User
        fields = ("id", "email", "username", "first_name", "last_name", "role", "is_active")
        read_only_fields = ("id", "email", "username", "role")

    def validate(self, attrs):
        permitted = {"first_name", "last_name", "is_active"}
        if set(self.initial_data) - permitted:
            raise serializers.ValidationError("Only names and account activation may be updated.")
        return attrs


class AdministratorManagementViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin,
                                     mixins.CreateModelMixin, mixins.UpdateModelMixin,
                                     viewsets.GenericViewSet):
    """Manage ordinary administrators. Super administrators are never exposed here."""

    permission_classes = [IsSuperAdmin]
    queryset = User.objects.filter(role=User.Role.ADMIN).order_by("id")
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["username", "email", "first_name", "last_name"]
    ordering_fields = ["id", "username", "is_active"]
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_serializer_class(self):
        return AdministratorCreateSerializer if self.action == "create" else AdministratorManagementSerializer
