from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from common.permissions import IsCommerceUser
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema, OpenApiTypes

from .mfa import MFAError, begin_setup, complete_login, disable, enable
from .models import MultiFactorState
from .serializers import UserSerializer


class MFAInput(serializers.Serializer):
    code = serializers.CharField(max_length=100, trim_whitespace=True, write_only=True)


class SetupInput(serializers.Serializer):
    password = serializers.CharField(max_length=4096, trim_whitespace=False, write_only=True)


class DisableInput(MFAInput, SetupInput):
    pass


@method_decorator(never_cache, name="dispatch")
@method_decorator(csrf_protect, name="dispatch")
class MFAView(APIView):
    permission_classes = [IsCommerceUser]

    def answer(self, callback):
        try:
            return Response(callback())
        except MFAError as exc:
            return Response({"detail": str(exc)}, status=exc.status)


class MFAStatusView(MFAView):
    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        return Response({"enabled": MultiFactorState.objects.filter(user=request.user, enabled=True).exists()})


class MFASetupView(MFAView):
    @extend_schema(request=SetupInput, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        serializer = SetupInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        return self.answer(lambda: begin_setup(request.user, serializer.validated_data["password"]))


class MFAEnableView(MFAView):
    @extend_schema(request=MFAInput, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        serializer = MFAInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        return self.answer(lambda: enable(request, serializer.validated_data["code"]))


class MFADisableView(MFAView):
    @extend_schema(request=DisableInput, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        serializer = DisableInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        return self.answer(lambda: disable(request, **serializer.validated_data))


class MFALoginView(MFAView):
    permission_classes = [AllowAny]

    @extend_schema(request=MFAInput, responses={200: UserSerializer})
    def post(self, request):
        serializer = MFAInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        return self.answer(lambda: UserSerializer(complete_login(request, serializer.validated_data["code"])).data)
