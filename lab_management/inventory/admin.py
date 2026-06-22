"""
Django Admin 管理后台配置
"""
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import User
from .models import UserProfile, Category, Supply, Reservation, OperationLog


class UserProfileInline(admin.StackedInline):
    model = UserProfile
    can_delete = False
    verbose_name_plural = '用户扩展信息'


class UserAdmin(BaseUserAdmin):
    inlines = (UserProfileInline,)
    list_display = ('username', 'email', 'get_role', 'is_staff', 'is_active')
    list_filter = ('is_staff', 'is_active')
    search_fields = ('username', 'email')

    def get_role(self, obj):
        try:
            return obj.profile.get_role_display()
        except UserProfile.DoesNotExist:
            return '未设置'
    get_role.short_description = '角色'


admin.site.unregister(User)
admin.site.register(User, UserAdmin)


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'description', 'supply_count', 'created_at')
    search_fields = ('name', 'description')
    list_per_page = 20

    def supply_count(self, obj):
        return obj.supplies.count()
    supply_count.short_description = '耗材数量'


@admin.register(Supply)
class SupplyAdmin(admin.ModelAdmin):
    list_display = ('item_code', 'name', 'category', 'specification', 'quantity', 'unit', 'is_low_stock', 'safety_stock', 'location')
    list_filter = ('category',)
    search_fields = ('item_code', 'name', 'specification')
    list_per_page = 20
    readonly_fields = ('created_at', 'updated_at')

    def is_low_stock(self, obj):
        return obj.is_low_stock
    is_low_stock.boolean = True
    is_low_stock.short_description = '低库存'


@admin.register(Reservation)
class ReservationAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'supply', 'quantity', 'status', 'created_at', 'reviewed_at', 'picked_at', 'returned_at')
    list_filter = ('status', 'created_at')
    search_fields = ('user__username', 'supply__name', 'supply__item_code', 'purpose')
    list_per_page = 20
    readonly_fields = ('created_at', 'updated_at')


@admin.register(OperationLog)
class OperationLogAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'user', 'action', 'target_type', 'target_name', 'ip_address')
    list_filter = ('action', 'created_at')
    search_fields = ('user__username', 'target_name', 'detail', 'action')
    list_per_page = 50
    readonly_fields = ('user', 'action', 'target_type', 'target_id', 'target_name', 'detail', 'ip_address', 'created_at')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
