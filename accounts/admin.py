from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import User, UserProfile


@admin.register(User)
class CommerceHubUserAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (
        ("CommerceHub role", {"fields": ("role",)}),
    )
    list_display = ("email", "username", "role", "is_active", "is_staff")
    list_filter = ("role", "is_active", "is_staff")


admin.site.register(UserProfile)
