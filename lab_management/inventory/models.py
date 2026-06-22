"""
数据模型 - 实验室耗材预约与库存管理系统
"""
from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone


class UserProfile(models.Model):
    """用户扩展信息"""
    ROLE_CHOICES = (
        ('admin', '管理员'),
        ('user', '普通用户'),
    )
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='profile', verbose_name='关联用户')
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='user', verbose_name='角色')
    phone = models.CharField(max_length=20, blank=True, null=True, verbose_name='联系电话')
    department = models.CharField(max_length=100, blank=True, null=True, verbose_name='所属部门')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='创建时间')

    class Meta:
        db_table = 'user_profile'
        verbose_name = '用户信息'
        verbose_name_plural = verbose_name

    def __str__(self):
        return f'{self.user.username} - {self.get_role_display()}'


class Category(models.Model):
    """耗材分类"""
    name = models.CharField(max_length=100, unique=True, verbose_name='分类名称')
    description = models.TextField(blank=True, null=True, verbose_name='描述')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='创建时间')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='更新时间')

    class Meta:
        db_table = 'category'
        verbose_name = '耗材分类'
        verbose_name_plural = verbose_name
        ordering = ['name']

    def __str__(self):
        return self.name


class Supply(models.Model):
    """耗材库存"""
    item_code = models.CharField(max_length=50, unique=True, verbose_name='物料编号')
    name = models.CharField(max_length=200, verbose_name='耗材名称')
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name='supplies', verbose_name='所属分类')
    specification = models.CharField(max_length=200, blank=True, null=True, verbose_name='规格型号')
    unit = models.CharField(max_length=20, default='个', verbose_name='单位')
    quantity = models.IntegerField(default=0, verbose_name='当前库存')
    safety_stock = models.IntegerField(default=10, verbose_name='安全库存')
    location = models.CharField(max_length=100, blank=True, null=True, verbose_name='存放位置')
    description = models.TextField(blank=True, null=True, verbose_name='备注描述')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='创建时间')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='更新时间')

    class Meta:
        db_table = 'supply'
        verbose_name = '耗材库存'
        verbose_name_plural = verbose_name
        ordering = ['category__name', 'name']

    def __str__(self):
        return f'{self.item_code} - {self.name}'

    @property
    def is_low_stock(self):
        """是否低于安全库存"""
        return self.quantity <= self.safety_stock

    @property
    def available_quantity(self):
        """可用库存（扣除待审批的预约量）"""
        from django.db.models import Sum
        reserved = Reservation.objects.filter(
            supply=self,
            status__in=['pending', 'approved'],
        ).aggregate(total=Sum('quantity'))['total'] or 0
        return self.quantity - reserved


class Reservation(models.Model):
    """预约申请"""
    STATUS_CHOICES = (
        ('pending', '待审批'),
        ('approved', '已批准待领用'),
        ('rejected', '已驳回'),
        ('picked', '已领用'),
        ('return_pending', '待确认归还'),
        ('returned', '已归还'),
        ('cancelled', '已取消'),
    )
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='reservations', verbose_name='申请人')
    supply = models.ForeignKey(Supply, on_delete=models.CASCADE, related_name='reservations', verbose_name='耗材')
    quantity = models.IntegerField(verbose_name='申请数量')
    purpose = models.TextField(verbose_name='用途说明')
    expected_return_date = models.DateField(blank=True, null=True, verbose_name='预计归还日期')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending', verbose_name='状态')
    review_comment = models.TextField(blank=True, null=True, verbose_name='审批意见')
    reviewed_by = models.ForeignKey(User, on_delete=models.SET_NULL, blank=True, null=True, related_name='reviewed_reservations', verbose_name='审批人')
    reviewed_at = models.DateTimeField(blank=True, null=True, verbose_name='审批时间')
    picked_by = models.ForeignKey(User, on_delete=models.SET_NULL, blank=True, null=True, related_name='picked_reservations', verbose_name='领用确认人')
    picked_at = models.DateTimeField(blank=True, null=True, verbose_name='领用时间')
    returned_by = models.ForeignKey(User, on_delete=models.SET_NULL, blank=True, null=True, related_name='returned_reservations', verbose_name='归还确认人')
    returned_at = models.DateTimeField(blank=True, null=True, verbose_name='归还时间')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='申请时间')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='更新时间')

    class Meta:
        db_table = 'reservation'
        verbose_name = '预约申请'
        verbose_name_plural = verbose_name
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.user.username} - {self.supply.name} x{self.quantity}'


class OperationLog(models.Model):
    """操作日志"""
    ACTION_CHOICES = (
        ('login', '用户登录'),
        ('logout', '用户登出'),
        ('category_create', '创建分类'),
        ('category_update', '更新分类'),
        ('category_delete', '删除分类'),
        ('supply_create', '创建耗材'),
        ('supply_update', '更新耗材'),
        ('supply_delete', '删除耗材'),
        ('supply_csv_import', 'CSV导入耗材'),
        ('reservation_create', '提交预约'),
        ('reservation_approve', '批准预约'),
        ('reservation_reject', '驳回预约'),
        ('reservation_cancel', '取消预约'),
        ('reservation_pick', '确认领用'),
        ('reservation_return_request', '申请归还'),
        ('reservation_return', '确认归还'),
        ('stock_adjust', '库存调整'),
    )
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='operation_logs', verbose_name='操作用户')
    action = models.CharField(max_length=50, choices=ACTION_CHOICES, verbose_name='操作类型')
    target_type = models.CharField(max_length=50, blank=True, null=True, verbose_name='目标类型')
    target_id = models.IntegerField(blank=True, null=True, verbose_name='目标ID')
    target_name = models.CharField(max_length=200, blank=True, null=True, verbose_name='目标名称')
    detail = models.TextField(blank=True, null=True, verbose_name='操作详情')
    ip_address = models.GenericIPAddressField(blank=True, null=True, verbose_name='IP地址')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='操作时间')

    class Meta:
        db_table = 'operation_log'
        verbose_name = '操作日志'
        verbose_name_plural = verbose_name
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.user.username if self.user else "system"} - {self.get_action_display()}'


def create_operation_log(user, action, target_type=None, target_id=None, target_name=None, detail=None, ip_address=None):
    """创建操作日志的辅助函数"""
    OperationLog.objects.create(
        user=user,
        action=action,
        target_type=target_type,
        target_id=target_id,
        target_name=target_name,
        detail=detail,
        ip_address=ip_address,
    )
