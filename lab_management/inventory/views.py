"""
视图函数 - 业务逻辑核心
"""
import csv
import io
from functools import wraps
from django.shortcuts import render, redirect, get_object_or_404
from django.http import HttpResponse, HttpResponseBadRequest, JsonResponse
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.db import transaction, DatabaseError
from django.db.models import F, Sum, Q, Count
from django.utils import timezone
from django.core.paginator import Paginator
from django.views.decorators.http import require_http_methods
from django.utils.decorators import decorator_from_middleware

from .models import (
    UserProfile, Category, Supply, Reservation, OperationLog,
    create_operation_log,
)
from .forms import (
    CategoryForm, SupplyForm, ReservationForm, ReviewForm,
    CSVImportForm, SupplySearchForm,
)


def get_client_ip(request):
    """获取客户端IP地址"""
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded_for:
        ip = x_forwarded_for.split(',')[0]
    else:
        ip = request.META.get('REMOTE_ADDR')
    return ip


def is_admin(user):
    """检查是否为管理员"""
    try:
        return user.is_authenticated and user.profile.role == 'admin'
    except UserProfile.DoesNotExist:
        return False


def admin_required(view_func):
    """管理员权限装饰器"""
    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect(f'/login/?next={request.path}')
        if not is_admin(request.user):
            messages.error(request, '您没有管理员权限')
            return redirect('inventory:dashboard')
        return view_func(request, *args, **kwargs)
    return _wrapped_view


def get_or_create_user_profile(user):
    """获取或创建用户扩展信息"""
    profile, created = UserProfile.objects.get_or_create(
        user=user,
        defaults={'role': 'user'},
    )
    return profile


def user_login(request):
    """用户登录"""
    if request.user.is_authenticated:
        return redirect('inventory:dashboard')

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')

        if not username or not password:
            messages.error(request, '请输入用户名和密码')
            return render(request, 'login.html')

        user = authenticate(request, username=username, password=password)
        if user is not None:
            get_or_create_user_profile(user)
            login(request, user)
            create_operation_log(
                user=user,
                action='login',
                detail=f'用户 {username} 登录系统',
                ip_address=get_client_ip(request),
            )
            next_url = request.GET.get('next', '/')
            messages.success(request, f'欢迎回来，{username}！')
            return redirect(next_url)
        else:
            messages.error(request, '用户名或密码错误')

    return render(request, 'login.html')


@login_required
def user_logout(request):
    """用户登出"""
    username = request.user.username
    create_operation_log(
        user=request.user,
        action='logout',
        detail=f'用户 {username} 登出系统',
        ip_address=get_client_ip(request),
    )
    logout(request)
    messages.success(request, '已安全退出登录')
    return redirect('inventory:login')


@login_required
def dashboard(request):
    """首页仪表盘"""
    user_is_admin = is_admin(request.user)
    context = {
        'is_admin': user_is_admin,
    }

    if user_is_admin:
        total_supplies = Supply.objects.count()
        total_categories = Category.objects.count()
        low_stock_count = Supply.objects.filter(quantity__lte=F('safety_stock')).count()
        pending_reservations = Reservation.objects.filter(status='pending').count()
        recent_reservations = Reservation.objects.select_related('user', 'supply').order_by('-created_at')[:10]
        recent_logs = OperationLog.objects.select_related('user').order_by('-created_at')[:10]

        context.update({
            'total_supplies': total_supplies,
            'total_categories': total_categories,
            'low_stock_count': low_stock_count,
            'pending_reservations': pending_reservations,
            'recent_reservations': recent_reservations,
            'recent_logs': recent_logs,
        })
    else:
        my_pending = Reservation.objects.filter(user=request.user, status='pending').count()
        my_approved = Reservation.objects.filter(user=request.user, status='approved').count()
        my_picked = Reservation.objects.filter(user=request.user, status='picked').count()
        my_reservations = Reservation.objects.filter(user=request.user).select_related('supply').order_by('-created_at')[:10]

        context.update({
            'my_pending': my_pending,
            'my_approved': my_approved,
            'my_picked': my_picked,
            'my_reservations': my_reservations,
        })

    return render(request, 'dashboard.html', context)


@login_required
def supply_list(request):
    """耗材列表（普通用户视图）"""
    form = SupplySearchForm(request.GET or None)
    supplies = Supply.objects.select_related('category').all()

    if form.is_valid():
        keyword = form.cleaned_data.get('keyword', '').strip()
        category = form.cleaned_data.get('category')
        low_stock_only = form.cleaned_data.get('low_stock_only', False)

        if keyword:
            supplies = supplies.filter(
                Q(item_code__icontains=keyword) |
                Q(name__icontains=keyword) |
                Q(specification__icontains=keyword)
            )
        if category:
            supplies = supplies.filter(category_id=category)
        if low_stock_only:
            supplies = supplies.filter(quantity__lte=F('safety_stock'))

    paginator = Paginator(supplies, 20)
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)

    context = {
        'form': form,
        'page_obj': page_obj,
        'is_admin': is_admin(request.user),
    }
    return render(request, 'supply_list.html', context)


@login_required
def supply_detail(request, pk):
    """耗材详情"""
    supply = get_object_or_404(Supply.objects.select_related('category'), pk=pk)
    reservations = Reservation.objects.filter(supply=supply).select_related('user').order_by('-created_at')[:10]
    context = {
        'supply': supply,
        'reservations': reservations,
        'is_admin': is_admin(request.user),
    }
    return render(request, 'supply_detail.html', context)


@login_required
@require_http_methods(['GET', 'POST'])
def reservation_create(request, pk):
    """提交预约申请 - 使用数据库行锁保证并发安全"""
    supply = get_object_or_404(Supply, pk=pk)

    if request.method == 'POST':
        form = ReservationForm(request.POST, supply=supply)
        if form.is_valid():
            try:
                with transaction.atomic():
                    supply_locked = Supply.objects.select_for_update().get(pk=supply.pk)

                    reserved = Reservation.objects.filter(
                        supply=supply_locked,
                        status__in=['pending', 'approved'],
                    ).aggregate(total=Sum('quantity'))['total'] or 0
                    available = supply_locked.quantity - reserved
                    request_quantity = form.cleaned_data['quantity']

                    if request_quantity > available:
                        messages.error(request, f'库存不足，当前可用库存为 {available} {supply_locked.unit}')
                        context = {'form': form, 'supply': supply}
                        return render(request, 'reservation_form.html', context)

                    reservation = Reservation.objects.create(
                        user=request.user,
                        supply=supply_locked,
                        quantity=request_quantity,
                        purpose=form.cleaned_data['purpose'],
                        expected_return_date=form.cleaned_data.get('expected_return_date'),
                        status='pending',
                    )

                    create_operation_log(
                        user=request.user,
                        action='reservation_create',
                        target_type='reservation',
                        target_id=reservation.id,
                        target_name=f'{supply_locked.name} x{request_quantity}',
                        detail=f'用户申请预约 {supply_locked.name}，数量 {request_quantity} {supply_locked.unit}，用途：{form.cleaned_data["purpose"]}',
                        ip_address=get_client_ip(request),
                    )

                messages.success(request, '预约申请已提交，等待管理员审批')
                return redirect('inventory:my_reservations')

            except DatabaseError as e:
                messages.error(request, f'系统错误：{str(e)}，请稍后重试')
        else:
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f'{form.fields[field].label}: {error}')
    else:
        form = ReservationForm(supply=supply)

    context = {
        'form': form,
        'supply': supply,
    }
    return render(request, 'reservation_form.html', context)


@login_required
def my_reservations(request):
    """查看我的预约"""
    status_filter = request.GET.get('status', '')
    reservations = Reservation.objects.filter(user=request.user).select_related('supply', 'supply__category')

    if status_filter:
        reservations = reservations.filter(status=status_filter)

    paginator = Paginator(reservations.order_by('-created_at'), 20)
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)

    context = {
        'page_obj': page_obj,
        'status_filter': status_filter,
        'status_choices': Reservation.STATUS_CHOICES,
    }
    return render(request, 'my_reservations.html', context)


@login_required
@require_http_methods(['POST'])
def reservation_cancel(request, pk):
    """取消我的预约"""
    reservation = get_object_or_404(Reservation, pk=pk, user=request.user)

    if reservation.status not in ['pending', 'approved']:
        messages.error(request, '当前状态下无法取消预约')
        return redirect('inventory:my_reservations')

    try:
        with transaction.atomic():
            reservation.status = 'cancelled'
            reservation.save()

            create_operation_log(
                user=request.user,
                action='reservation_cancel',
                target_type='reservation',
                target_id=reservation.id,
                target_name=f'{reservation.supply.name} x{reservation.quantity}',
                detail=f'用户取消预约 {reservation.supply.name}，数量 {reservation.quantity}',
                ip_address=get_client_ip(request),
            )

        messages.success(request, '预约已取消')
    except Exception as e:
        messages.error(request, f'取消失败：{str(e)}')

    return redirect('inventory:my_reservations')


@admin_required
def category_list(request):
    """分类列表"""
    categories = Category.objects.annotate(
        supply_count=Count('supplies'),
    ).order_by('name')
    context = {'categories': categories}
    return render(request, 'admin/category_list.html', context)


@admin_required
@require_http_methods(['GET', 'POST'])
def category_create(request):
    """创建分类"""
    if request.method == 'POST':
        form = CategoryForm(request.POST)
        if form.is_valid():
            category = form.save()
            create_operation_log(
                user=request.user,
                action='category_create',
                target_type='category',
                target_id=category.id,
                target_name=category.name,
                detail=f'创建分类：{category.name}',
                ip_address=get_client_ip(request),
            )
            messages.success(request, '分类创建成功')
            return redirect('inventory:category_list')
        else:
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f'{form.fields[field].label}: {error}')
    else:
        form = CategoryForm()
    return render(request, 'admin/category_form.html', {'form': form})


@admin_required
@require_http_methods(['GET', 'POST'])
def category_update(request, pk):
    """更新分类"""
    category = get_object_or_404(Category, pk=pk)
    if request.method == 'POST':
        form = CategoryForm(request.POST, instance=category)
        if form.is_valid():
            category = form.save()
            create_operation_log(
                user=request.user,
                action='category_update',
                target_type='category',
                target_id=category.id,
                target_name=category.name,
                detail=f'更新分类：{category.name}',
                ip_address=get_client_ip(request),
            )
            messages.success(request, '分类更新成功')
            return redirect('inventory:category_list')
        else:
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f'{form.fields[field].label}: {error}')
    else:
        form = CategoryForm(instance=category)
    return render(request, 'admin/category_form.html', {'form': form, 'category': category})


@admin_required
@require_http_methods(['POST'])
def category_delete(request, pk):
    """删除分类"""
    category = get_object_or_404(Category, pk=pk)
    if category.supplies.exists():
        messages.error(request, '该分类下存在耗材，无法删除')
        return redirect('inventory:category_list')

    try:
        category_name = category.name
        category.delete()
        create_operation_log(
            user=request.user,
            action='category_delete',
            target_type='category',
            target_id=pk,
            target_name=category_name,
            detail=f'删除分类：{category_name}',
            ip_address=get_client_ip(request),
        )
        messages.success(request, '分类已删除')
    except Exception as e:
        messages.error(request, f'删除失败：{str(e)}')
    return redirect('inventory:category_list')


@admin_required
def admin_supply_list(request):
    """管理员耗材列表"""
    form = SupplySearchForm(request.GET or None)
    supplies = Supply.objects.select_related('category').all()

    if form.is_valid():
        keyword = form.cleaned_data.get('keyword', '').strip()
        category = form.cleaned_data.get('category')
        low_stock_only = form.cleaned_data.get('low_stock_only', False)

        if keyword:
            supplies = supplies.filter(
                Q(item_code__icontains=keyword) |
                Q(name__icontains=keyword) |
                Q(specification__icontains=keyword)
            )
        if category:
            supplies = supplies.filter(category_id=category)
        if low_stock_only:
            supplies = supplies.filter(quantity__lte=F('safety_stock'))

    paginator = Paginator(supplies, 20)
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)

    context = {
        'form': form,
        'page_obj': page_obj,
    }
    return render(request, 'admin/supply_list.html', context)


@admin_required
@require_http_methods(['GET', 'POST'])
def supply_create(request):
    """创建耗材"""
    if request.method == 'POST':
        form = SupplyForm(request.POST)
        if form.is_valid():
            supply = form.save()
            create_operation_log(
                user=request.user,
                action='supply_create',
                target_type='supply',
                target_id=supply.id,
                target_name=supply.name,
                detail=f'创建耗材：{supply.item_code} {supply.name}，初始库存 {supply.quantity} {supply.unit}',
                ip_address=get_client_ip(request),
            )
            messages.success(request, '耗材创建成功')
            return redirect('inventory:admin_supply_list')
        else:
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f'{form.fields[field].label}: {error}')
    else:
        form = SupplyForm()
    return render(request, 'admin/supply_form.html', {'form': form})


@admin_required
@require_http_methods(['GET', 'POST'])
def supply_update(request, pk):
    """更新耗材"""
    supply = get_object_or_404(Supply, pk=pk)
    old_quantity = supply.quantity
    if request.method == 'POST':
        form = SupplyForm(request.POST, instance=supply)
        if form.is_valid():
            new_supply = form.save()
            qty_change = new_supply.quantity - old_quantity
            if qty_change != 0:
                create_operation_log(
                    user=request.user,
                    action='stock_adjust',
                    target_type='supply',
                    target_id=new_supply.id,
                    target_name=new_supply.name,
                    detail=f'库存调整：{old_quantity} -> {new_supply.quantity}（{qty_change:+d} {new_supply.unit}）',
                    ip_address=get_client_ip(request),
                )
            create_operation_log(
                user=request.user,
                action='supply_update',
                target_type='supply',
                target_id=new_supply.id,
                target_name=new_supply.name,
                detail=f'更新耗材信息：{new_supply.item_code} {new_supply.name}',
                ip_address=get_client_ip(request),
            )
            messages.success(request, '耗材更新成功')
            return redirect('inventory:admin_supply_list')
        else:
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f'{form.fields[field].label}: {error}')
    else:
        form = SupplyForm(instance=supply)
    return render(request, 'admin/supply_form.html', {'form': form, 'supply': supply})


@admin_required
@require_http_methods(['POST'])
def supply_delete(request, pk):
    """删除耗材"""
    supply = get_object_or_404(Supply, pk=pk)
    active_reservations = Reservation.objects.filter(
        supply=supply,
        status__in=['pending', 'approved', 'picked'],
    )
    if active_reservations.exists():
        messages.error(request, '该耗材存在进行中的预约/领用，无法删除')
        return redirect('inventory:admin_supply_list')

    try:
        supply_name = f'{supply.item_code} {supply.name}'
        supply.delete()
        create_operation_log(
            user=request.user,
            action='supply_delete',
            target_type='supply',
            target_id=pk,
            target_name=supply_name,
            detail=f'删除耗材：{supply_name}',
            ip_address=get_client_ip(request),
        )
        messages.success(request, '耗材已删除')
    except Exception as e:
        messages.error(request, f'删除失败：{str(e)}')
    return redirect('inventory:admin_supply_list')


@admin_required
@require_http_methods(['GET', 'POST'])
def supply_csv_import(request):
    """CSV批量导入耗材 - 完整校验和行级结果展示"""
    import_results = []
    if request.method == 'POST':
        form = CSVImportForm(request.POST, request.FILES)
        if form.is_valid():
            csv_file = request.FILES['csv_file']

            if not csv_file.name.endswith('.csv'):
                messages.error(request, '请上传 .csv 格式的文件')
                return render(request, 'admin/csv_import.html', {'form': form})

            try:
                content = csv_file.read().decode('utf-8-sig')
            except UnicodeDecodeError:
                try:
                    csv_file.seek(0)
                    content = csv_file.read().decode('gbk')
                except UnicodeDecodeError:
                    messages.error(request, '文件编码不支持，请使用 UTF-8 或 GBK 编码')
                    return render(request, 'admin/csv_import.html', {'form': form})

            reader = csv.DictReader(io.StringIO(content))

            required_fields = {'item_code', 'name', 'category', 'quantity', 'safety_stock'}
            header_fields = set(reader.fieldnames or [])
            missing = required_fields - header_fields
            if missing:
                messages.error(request, f'CSV表头缺少必填字段：{", ".join(missing)}。必填字段：item_code, name, category, quantity, safety_stock')
                return render(request, 'admin/csv_import.html', {'form': form})

            seen_item_codes = set()
            duplicate_in_file = set()
            row_num = 0

            all_rows = []
            for row in reader:
                row_num += 1
                all_rows.append((row_num, row))
                code = (row.get('item_code') or '').strip()
                if code:
                    if code in seen_item_codes:
                        duplicate_in_file.add(code)
                    seen_item_codes.add(code)

            existing_codes = set(Supply.objects.filter(item_code__in=seen_item_codes).values_list('item_code', flat=True))
            existing_category_names = set(Category.objects.values_list('name', flat=True))

            success_count = 0
            error_count = 0

            try:
                with transaction.atomic():
                    for row_num, row in all_rows:
                        errors = []
                        warnings = []

                        item_code = (row.get('item_code') or '').strip()
                        name = (row.get('name') or '').strip()
                        category_name = (row.get('category') or '').strip()
                        specification = (row.get('specification') or '').strip()
                        unit = (row.get('unit') or '').strip() or '个'
                        quantity_str = (row.get('quantity') or '').strip()
                        safety_stock_str = (row.get('safety_stock') or '').strip()
                        location = (row.get('location') or '').strip()
                        description = (row.get('description') or '').strip()

                        if not item_code:
                            errors.append('物料编号为空')
                        if not name:
                            errors.append('耗材名称为空')
                        if not category_name:
                            errors.append('分类名称为空')
                        if not quantity_str:
                            errors.append('数量为空')
                        if not safety_stock_str:
                            errors.append('安全库存为空')

                        if item_code and item_code in duplicate_in_file:
                            errors.append(f'物料编号 "{item_code}" 在CSV文件中重复')

                        if item_code and item_code in existing_codes:
                            errors.append(f'物料编号 "{item_code}" 已存在于数据库')

                        if category_name and category_name not in existing_category_names:
                            errors.append(f'分类 "{category_name}" 不存在，请先在分类管理中创建')

                        quantity = None
                        if quantity_str:
                            try:
                                quantity = int(quantity_str)
                                if quantity < 0:
                                    errors.append('数量不能为负数')
                            except (ValueError, TypeError):
                                errors.append(f'数量 "{quantity_str}" 不是合法的整数')

                        safety_stock = None
                        if safety_stock_str:
                            try:
                                safety_stock = int(safety_stock_str)
                                if safety_stock < 0:
                                    errors.append('安全库存不能为负数')
                            except (ValueError, TypeError):
                                errors.append(f'安全库存 "{safety_stock_str}" 不是合法的整数')

                        if errors:
                            error_count += 1
                            import_results.append({
                                'row': row_num,
                                'item_code': item_code,
                                'name': name,
                                'status': 'error',
                                'message': '；'.join(errors),
                            })
                            continue

                        try:
                            category = Category.objects.get(name=category_name)

                            supply = Supply.objects.create(
                                item_code=item_code,
                                name=name,
                                category=category,
                                specification=specification,
                                unit=unit,
                                quantity=quantity,
                                safety_stock=safety_stock,
                                location=location,
                                description=description,
                            )

                            success_count += 1
                            import_results.append({
                                'row': row_num,
                                'item_code': item_code,
                                'name': name,
                                'status': 'success',
                                'message': f'导入成功，ID={supply.id}',
                            })

                            existing_codes.add(item_code)

                        except Exception as e:
                            error_count += 1
                            import_results.append({
                                'row': row_num,
                                'item_code': item_code,
                                'name': name,
                                'status': 'error',
                                'message': f'系统错误：{str(e)}',
                            })

            except Exception as e:
                messages.error(request, f'导入过程发生错误，已全部回滚：{str(e)}')
                import_results = []

            summary_detail = f'CSV批量导入完成：成功 {success_count} 条，失败 {error_count} 条，总计 {len(all_rows)} 条'
            create_operation_log(
                user=request.user,
                action='supply_csv_import',
                target_type='supply',
                detail=summary_detail,
                ip_address=get_client_ip(request),
            )

            messages.success(request, summary_detail)
        else:
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f'{form.fields[field].label}: {error}')
    else:
        form = CSVImportForm()

    context = {
        'form': form,
        'import_results': import_results,
    }
    return render(request, 'admin/csv_import.html', context)


@admin_required
def admin_reservation_list(request):
    """管理员预约列表"""
    status_filter = request.GET.get('status', '')
    reservations = Reservation.objects.select_related('user', 'supply', 'supply__category')

    if status_filter:
        reservations = reservations.filter(status=status_filter)

    paginator = Paginator(reservations.order_by('-created_at'), 20)
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)

    context = {
        'page_obj': page_obj,
        'status_filter': status_filter,
        'status_choices': Reservation.STATUS_CHOICES,
    }
    return render(request, 'admin/reservation_list.html', context)


@login_required
@require_http_methods(['POST'])
def reservation_request_return(request, pk):
    """普通用户申请归还，状态picked -> return_pending"""
    reservation = get_object_or_404(
        Reservation.objects.select_related('supply'),
        pk=pk,
        user=request.user,
    )
    if reservation.status != 'picked':
        messages.error(request, '当前状态下无法申请归还')
        return redirect('inventory:my_reservations')

    try:
        with transaction.atomic():
            reservation.status = 'return_pending'
            reservation.save()

            create_operation_log(
                user=request.user,
                action='reservation_return_request',
                target_type='reservation',
                target_id=reservation.id,
                target_name=f'{reservation.supply.name} x{reservation.quantity}',
                detail=f'用户申请归还：{reservation.supply.name} x{reservation.quantity}，等待管理员确认',
                ip_address=get_client_ip(request),
            )

        messages.success(request, '归还申请已提交，等待管理员确认')
    except DatabaseError as e:
        messages.error(request, f'系统错误：{str(e)}')

    return redirect('inventory:my_reservations')


@admin_required
@require_http_methods(['GET', 'POST'])
def reservation_review(request, pk):
    """统一审批入口（兼容旧调用：action=approve/reject）"""
    reservation = get_object_or_404(
        Reservation.objects.select_related('supply', 'user'),
        pk=pk,
    )
    if reservation.status != 'pending':
        messages.error(request, '该预约当前状态不是待审批')
        return redirect('inventory:admin_reservation_list')

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'approve':
            return reservation_approve(request, pk)
        elif action == 'reject':
            return reservation_reject(request, pk)
        else:
            messages.error(request, '无效的审批操作')
            return redirect('inventory:admin_reservation_list')

    form = ReviewForm()
    context = {
        'form': form,
        'reservation': reservation,
        'action': 'review',
    }
    return render(request, 'admin/review_form.html', context)


@admin_required
@require_http_methods(['GET', 'POST'])
def reservation_approve(request, pk):
    """批准预约 - 使用行锁确保并发安全"""
    reservation = get_object_or_404(
        Reservation.objects.select_related('supply', 'user'),
        pk=pk,
    )

    if reservation.status != 'pending':
        messages.error(request, '该预约当前状态不是待审批，无法批准')
        return redirect('inventory:admin_reservation_list')

    if request.method == 'POST':
        form = ReviewForm(request.POST)
        if form.is_valid():
            try:
                with transaction.atomic():
                    supply = Supply.objects.select_for_update().get(pk=reservation.supply_id)

                    other_reserved = Reservation.objects.filter(
                        supply=supply,
                        status__in=['pending', 'approved'],
                    ).exclude(pk=reservation.pk).aggregate(total=Sum('quantity'))['total'] or 0

                    available = supply.quantity - other_reserved
                    if reservation.quantity > available:
                        messages.error(request, f'库存不足，当前可用库存为 {available} {supply.unit}')
                        return redirect('inventory:admin_reservation_list')

                    reservation.status = 'approved'
                    reservation.review_comment = form.cleaned_data.get('comment') or '审批通过'
                    reservation.reviewed_by = request.user
                    reservation.reviewed_at = timezone.now()
                    reservation.save()

                    create_operation_log(
                        user=request.user,
                        action='reservation_approve',
                        target_type='reservation',
                        target_id=reservation.id,
                        target_name=f'{reservation.user.username} - {supply.name} x{reservation.quantity}',
                        detail=f'批准预约：用户 {reservation.user.username} 申请 {supply.name} x{reservation.quantity}，可用库存 {available} -> {available - reservation.quantity}',
                        ip_address=get_client_ip(request),
                    )

                messages.success(request, '预约已批准')
                return redirect('inventory:admin_reservation_list')

            except DatabaseError as e:
                messages.error(request, f'系统错误：{str(e)}')
        else:
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f'{form.fields[field].label}: {error}')
    else:
        form = ReviewForm()

    context = {
        'form': form,
        'reservation': reservation,
        'action': 'approve',
    }
    return render(request, 'admin/review_form.html', context)


@admin_required
@require_http_methods(['GET', 'POST'])
def reservation_reject(request, pk):
    """驳回预约"""
    reservation = get_object_or_404(
        Reservation.objects.select_related('supply', 'user'),
        pk=pk,
    )

    if reservation.status != 'pending':
        messages.error(request, '该预约当前状态不是待审批，无法驳回')
        return redirect('inventory:admin_reservation_list')

    if request.method == 'POST':
        form = ReviewForm(request.POST)
        if form.is_valid():
            comment = form.cleaned_data.get('comment')
            if not comment:
                messages.error(request, '驳回时请填写审批意见')
            else:
                try:
                    with transaction.atomic():
                        reservation.status = 'rejected'
                        reservation.review_comment = comment
                        reservation.reviewed_by = request.user
                        reservation.reviewed_at = timezone.now()
                        reservation.save()

                        create_operation_log(
                            user=request.user,
                            action='reservation_reject',
                            target_type='reservation',
                            target_id=reservation.id,
                            target_name=f'{reservation.user.username} - {reservation.supply.name} x{reservation.quantity}',
                            detail=f'驳回预约：用户 {reservation.user.username} 申请 {reservation.supply.name} x{reservation.quantity}，原因：{comment}',
                            ip_address=get_client_ip(request),
                        )

                    messages.success(request, '预约已驳回')
                    return redirect('inventory:admin_reservation_list')
                except Exception as e:
                    messages.error(request, f'操作失败：{str(e)}')
        else:
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f'{form.fields[field].label}: {error}')
    else:
        form = ReviewForm()

    context = {
        'form': form,
        'reservation': reservation,
        'action': 'reject',
    }
    return render(request, 'admin/review_form.html', context)


@admin_required
@require_http_methods(['POST'])
def reservation_pick(request, pk):
    """确认领用 - 扣减库存，使用行锁保证原子性"""
    reservation = get_object_or_404(
        Reservation.objects.select_related('supply'),
        pk=pk,
    )

    if reservation.status != 'approved':
        messages.error(request, '该预约尚未批准，无法领用')
        return redirect('inventory:admin_reservation_list')

    try:
        with transaction.atomic():
            supply = Supply.objects.select_for_update().get(pk=reservation.supply_id)

            if supply.quantity < reservation.quantity:
                messages.error(request, f'库存不足！当前库存 {supply.quantity} {supply.unit}，需要 {reservation.quantity} {supply.unit}')
                return redirect('inventory:admin_reservation_list')

            old_qty = supply.quantity
            supply.quantity = F('quantity') - reservation.quantity
            supply.save()
            supply.refresh_from_db()

            reservation.status = 'picked'
            reservation.picked_by = request.user
            reservation.picked_at = timezone.now()
            reservation.save()

            create_operation_log(
                user=request.user,
                action='reservation_pick',
                target_type='reservation',
                target_id=reservation.id,
                target_name=f'{reservation.user.username} - {supply.name} x{reservation.quantity}',
                detail=f'确认领用：用户 {reservation.user.username} 领用 {supply.name}，库存 {old_qty} -> {supply.quantity}（-{reservation.quantity}）',
                ip_address=get_client_ip(request),
            )

        messages.success(request, '领用确认成功，库存已扣减')
    except DatabaseError as e:
        messages.error(request, f'系统错误：{str(e)}')

    return redirect('inventory:admin_reservation_list')


@admin_required
@require_http_methods(['POST'])
def reservation_return(request, pk):
    """确认归还 - 增加库存"""
    reservation = get_object_or_404(
        Reservation.objects.select_related('supply'),
        pk=pk,
    )

    if reservation.status not in ('picked', 'return_pending'):
        messages.error(request, '当前状态下无法确认归还')
        return redirect('inventory:admin_reservation_list')

    try:
        with transaction.atomic():
            supply = Supply.objects.select_for_update().get(pk=reservation.supply_id)

            old_qty = supply.quantity
            supply.quantity = F('quantity') + reservation.quantity
            supply.save()
            supply.refresh_from_db()

            reservation.status = 'returned'
            reservation.returned_by = request.user
            reservation.returned_at = timezone.now()
            reservation.save()

            create_operation_log(
                user=request.user,
                action='reservation_return',
                target_type='reservation',
                target_id=reservation.id,
                target_name=f'{reservation.user.username} - {supply.name} x{reservation.quantity}',
                detail=f'确认归还：用户 {reservation.user.username} 归还 {supply.name}，库存 {old_qty} -> {supply.quantity}（+{reservation.quantity}）',
                ip_address=get_client_ip(request),
            )

        messages.success(request, '归还确认成功，库存已恢复')
    except DatabaseError as e:
        messages.error(request, f'系统错误：{str(e)}')

    return redirect('inventory:admin_reservation_list')


@admin_required
def low_stock_alert(request):
    """低库存提醒"""
    low_stock_items = Supply.objects.select_related('category').filter(
        quantity__lte=F('safety_stock'),
    ).order_by('quantity')

    enriched_items = []
    for s in low_stock_items:
        gap = s.safety_stock - s.quantity
        if s.quantity == 0:
            priority_label = '紧急'
            priority_class = 'bg-danger'
            row_class = 'table-danger'
            priority_icon = '🔴'
        elif s.quantity <= s.safety_stock // 2:
            priority_label = '高'
            priority_class = 'bg-warning text-dark'
            row_class = 'table-warning'
            priority_icon = '⚠️'
        else:
            priority_label = '中'
            priority_class = 'bg-info'
            row_class = 'table-warning'
            priority_icon = 'ℹ️'
        enriched_items.append({
            'supply': s,
            'gap': gap,
            'priority_label': priority_label,
            'priority_class': priority_class,
            'row_class': row_class,
            'priority_icon': priority_icon,
        })

    context = {
        'low_stock_items': enriched_items,
        'total_count': len(enriched_items),
    }
    return render(request, 'admin/low_stock.html', context)


@admin_required
def operation_log_list(request):
    """操作日志"""
    action_filter = request.GET.get('action', '')
    logs = OperationLog.objects.select_related('user')

    if action_filter:
        logs = logs.filter(action=action_filter)

    paginator = Paginator(logs.order_by('-created_at'), 50)
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)

    context = {
        'page_obj': page_obj,
        'action_filter': action_filter,
        'action_choices': OperationLog.ACTION_CHOICES,
    }
    return render(request, 'admin/operation_logs.html', context)
