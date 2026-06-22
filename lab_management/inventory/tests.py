"""
单元测试和集成测试
"""
from django.test import TestCase, TransactionTestCase, Client
from django.contrib.auth.models import User
from django.db import transaction, IntegrityError
from django.urls import reverse
from io import BytesIO

from .models import UserProfile, Category, Supply, Reservation, OperationLog


class UserModelTest(TestCase):
    """用户模型测试"""

    def setUp(self):
        self.user = User.objects.create_user(username='testuser', password='pass123')
        self.profile = UserProfile.objects.create(user=self.user, role='user')

    def test_user_profile_created(self):
        self.assertEqual(self.user.profile.role, 'user')
        self.assertEqual(str(self.profile), 'testuser - 普通用户')


class CategoryModelTest(TestCase):
    """分类模型测试"""

    def test_unique_category_name(self):
        Category.objects.create(name='玻璃器皿')
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Category.objects.create(name='玻璃器皿')


class SupplyModelTest(TestCase):
    """耗材模型测试"""

    def setUp(self):
        self.cat = Category.objects.create(name='测试分类')
        self.supply = Supply.objects.create(
            item_code='TEST-001',
            name='测试耗材',
            category=self.cat,
            quantity=100,
            safety_stock=20,
            unit='个',
        )

    def test_unique_item_code(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Supply.objects.create(
                    item_code='TEST-001',
                    name='重复编号',
                    category=self.cat,
                    quantity=10,
                )

    def test_is_low_stock_true(self):
        self.supply.quantity = 10
        self.supply.save()
        self.assertTrue(self.supply.is_low_stock)

    def test_is_low_stock_false(self):
        self.assertFalse(self.supply.is_low_stock)

    def test_negative_quantity_not_allowed(self):
        from .forms import SupplyForm
        form = SupplyForm({
            'item_code': 'T', 'name': 'T', 'category': self.cat.id,
            'quantity': -5, 'safety_stock': 0, 'unit': '个',
        })
        self.assertFalse(form.is_valid())
        self.assertIn('quantity', form.errors)

    def test_delete_category_with_supplies_blocked(self):
        response = self.client.post('/login/', {'username': 'a', 'password': 'a'})
        admin = User.objects.create_user('admin', password='admin', is_superuser=True, is_staff=True)
        UserProfile.objects.create(user=admin, role='admin')
        self.client.login(username='admin', password='admin')
        url = reverse('inventory:category_delete', args=[self.cat.id])
        response = self.client.post(url)
        cat_exists = Category.objects.filter(id=self.cat.id).exists()
        self.assertTrue(cat_exists)


class ReservationModelTest(TestCase):
    """预约模型测试"""

    def setUp(self):
        self.user = User.objects.create_user(username='user', password='pass')
        UserProfile.objects.create(user=self.user, role='user')
        self.cat = Category.objects.create(name='C')
        self.supply = Supply.objects.create(
            item_code='R001', name='R耗材', category=self.cat,
            quantity=50, safety_stock=10, unit='个',
        )

    def test_status_flow(self):
        r = Reservation.objects.create(
            user=self.user, supply=self.supply,
            quantity=5, purpose='test', status='pending',
        )
        self.assertEqual(r.status, 'pending')
        r.status = 'approved'
        r.save()
        r.refresh_from_db()
        self.assertEqual(r.status, 'approved')


class ConcurrentStockTest(TransactionTestCase):
    """并发库存测试 - 使用事务测试类保证不交叉污染"""

    def setUp(self):
        self.user1 = User.objects.create_user('u1', password='p')
        self.user2 = User.objects.create_user('u2', password='p')
        UserProfile.objects.create(user=self.user1, role='user')
        UserProfile.objects.create(user=self.user2, role='user')
        self.cat = Category.objects.create(name='并发测试')
        self.supply = Supply.objects.create(
            item_code='CON-001', name='并发耗材', category=self.cat,
            quantity=10, safety_stock=2, unit='个',
        )

    def test_pick_reduces_stock_atomically(self):
        """测试领用扣减库存的原子性"""
        admin = User.objects.create_user('adm', password='p', is_staff=True, is_superuser=True)
        UserProfile.objects.create(user=admin, role='admin')

        r = Reservation.objects.create(
            user=self.user1, supply=self.supply,
            quantity=5, purpose='t', status='approved',
        )

        self.client.login(username='adm', password='p')
        url = reverse('inventory:reservation_pick', args=[r.id])
        response = self.client.post(url)

        self.supply.refresh_from_db()
        self.assertEqual(self.supply.quantity, 5)
        r.refresh_from_db()
        self.assertEqual(r.status, 'picked')

    def test_return_increases_stock(self):
        """测试归还恢复库存"""
        admin = User.objects.create_user('adm', password='p', is_staff=True, is_superuser=True)
        UserProfile.objects.create(user=admin, role='admin')

        r = Reservation.objects.create(
            user=self.user1, supply=self.supply,
            quantity=3, purpose='t', status='picked',
        )
        self.supply.quantity = 7
        self.supply.save()

        self.client.login(username='adm', password='p')
        url = reverse('inventory:reservation_return', args=[r.id])
        response = self.client.post(url)

        self.supply.refresh_from_db()
        self.assertEqual(self.supply.quantity, 10)
        r.refresh_from_db()
        self.assertEqual(r.status, 'returned')

    def test_cannot_pick_when_insufficient_stock(self):
        """库存不足时无法领用"""
        admin = User.objects.create_user('adm', password='p', is_staff=True, is_superuser=True)
        UserProfile.objects.create(user=admin, role='admin')

        r = Reservation.objects.create(
            user=self.user1, supply=self.supply,
            quantity=100, purpose='t', status='approved',
        )

        self.client.login(username='adm', password='p')
        url = reverse('inventory:reservation_pick', args=[r.id])
        response = self.client.post(url)

        self.supply.refresh_from_db()
        self.assertEqual(self.supply.quantity, 10)
        r.refresh_from_db()
        self.assertEqual(r.status, 'approved')

    def test_reservation_exceeds_available_quantity(self):
        """预约时超过可用库存应被拒绝（表单校验）"""
        self.client.login(username='u1', password='p')
        url = reverse('inventory:reservation_create', args=[self.supply.id])
        response = self.client.post(url, {
            'quantity': 999,
            'purpose': '超过库存',
        })
        self.assertEqual(Reservation.objects.count(), 0)


class ViewAccessTest(TestCase):
    """视图访问权限测试"""

    def setUp(self):
        self.admin = User.objects.create_user('adm', password='p', is_staff=True, is_superuser=True)
        self.user = User.objects.create_user('usr', password='p')
        UserProfile.objects.create(user=self.admin, role='admin')
        UserProfile.objects.create(user=self.user, role='user')
        self.client = Client()

    def test_login_page_accessible(self):
        response = self.client.get(reverse('inventory:login'))
        self.assertEqual(response.status_code, 200)

    def test_dashboard_requires_login(self):
        response = self.client.get(reverse('inventory:dashboard'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login/', response.url)

    def test_admin_only_views_blocked_for_user(self):
        self.client.login(username='usr', password='p')
        admin_urls = [
            reverse('inventory:category_list'),
            reverse('inventory:category_create'),
            reverse('inventory:admin_supply_list'),
            reverse('inventory:supply_create'),
            reverse('inventory:supply_csv_import'),
            reverse('inventory:admin_reservation_list'),
            reverse('inventory:low_stock_alert'),
            reverse('inventory:operation_log_list'),
        ]
        for url in admin_urls:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302, f'{url} 应该重定向普通用户')

    def test_admin_views_accessible_for_admin(self):
        self.client.login(username='adm', password='p')
        cat = Category.objects.create(name='TC')
        Supply.objects.create(item_code='V', name='V', category=cat, quantity=1)
        admin_urls = [
            reverse('inventory:category_list'),
            reverse('inventory:category_create'),
            reverse('inventory:admin_supply_list'),
            reverse('inventory:supply_create'),
            reverse('inventory:supply_csv_import'),
            reverse('inventory:admin_reservation_list'),
            reverse('inventory:low_stock_alert'),
            reverse('inventory:operation_log_list'),
            reverse('inventory:category_update', args=[cat.id]),
        ]
        for url in admin_urls:
            response = self.client.get(url)
            self.assertIn(response.status_code, [200, 302], f'{url} 返回 {response.status_code}')


class CSVImportTest(TestCase):
    """CSV导入测试"""

    def setUp(self):
        self.admin = User.objects.create_user('adm', password='p', is_staff=True, is_superuser=True)
        UserProfile.objects.create(user=self.admin, role='admin')
        self.cat = Category.objects.create(name='玻璃器皿')
        self.client.login(username='adm', password='p')

    def _make_csv(self, rows, header=None):
        if header is None:
            header = 'item_code,name,category,specification,unit,quantity,safety_stock,location,description'
        lines = [header]
        for row in rows:
            lines.append(','.join(str(x) if x is not None else '' for x in row))
        return BytesIO('\n'.join(lines).encode('utf-8-sig'))

    def test_successful_import(self):
        csv_file = self._make_csv([
            ['NEW-001', '新耗材', '玻璃器皿', '规格', '个', 50, 10, '位置', '描述'],
            ['NEW-002', '新耗材2', '玻璃器皿', '', '瓶', 20, 5, '', ''],
        ])
        url = reverse('inventory:supply_csv_import')
        response = self.client.post(url, {'csv_file': csv_file}, follow=True)
        self.assertEqual(Supply.objects.filter(item_code__startswith='NEW-').count(), 2)

    def test_missing_required_fields_rejected(self):
        csv_file = self._make_csv([
            ['', '有名称', '玻璃器皿', '', '个', 10, 5, '', ''],
        ])
        url = reverse('inventory:supply_csv_import')
        response = self.client.post(url, {'csv_file': csv_file}, follow=True)
        self.assertEqual(Supply.objects.count(), 0)

    def test_duplicate_item_code_in_csv_rejected(self):
        csv_file = self._make_csv([
            ['DUP-1', '耗材1', '玻璃器皿', '', '个', 10, 5, '', ''],
            ['DUP-1', '耗材2', '玻璃器皿', '', '个', 20, 5, '', ''],
        ])
        url = reverse('inventory:supply_csv_import')
        response = self.client.post(url, {'csv_file': csv_file}, follow=True)
        self.assertEqual(Supply.objects.count(), 0)

    def test_existing_item_code_rejected(self):
        Supply.objects.create(item_code='EX-001', name='已有', category=self.cat, quantity=1, safety_stock=0)
        csv_file = self._make_csv([
            ['EX-001', '新的', '玻璃器皿', '', '个', 10, 5, '', ''],
        ])
        url = reverse('inventory:supply_csv_import')
        response = self.client.post(url, {'csv_file': csv_file}, follow=True)
        self.assertEqual(Supply.objects.filter(item_code='EX-001').count(), 1)

    def test_unknown_category_rejected(self):
        csv_file = self._make_csv([
            ['UNK-001', '未知分类耗材', '不存在的分类', '', '个', 10, 5, '', ''],
        ])
        url = reverse('inventory:supply_csv_import')
        response = self.client.post(url, {'csv_file': csv_file}, follow=True)
        self.assertEqual(Supply.objects.count(), 0)

    def test_negative_quantity_rejected(self):
        csv_file = self._make_csv([
            ['NEG-001', '负数', '玻璃器皿', '', '个', -5, 10, '', ''],
        ])
        url = reverse('inventory:supply_csv_import')
        response = self.client.post(url, {'csv_file': csv_file}, follow=True)
        self.assertEqual(Supply.objects.count(), 0)

    def test_invalid_quantity_format_rejected(self):
        csv_file = self._make_csv([
            ['INV-001', '非法数量', '玻璃器皿', '', '个', 'abc', 5, '', ''],
        ])
        url = reverse('inventory:supply_csv_import')
        response = self.client.post(url, {'csv_file': csv_file}, follow=True)
        self.assertEqual(Supply.objects.count(), 0)

    def test_invalid_header_rejected(self):
        csv_file = self._make_csv(
            [['A', 'B', 'C', 1, 2]],
            header='wrong,header,fields,bad,columns',
        )
        url = reverse('inventory:supply_csv_import')
        response = self.client.post(url, {'csv_file': csv_file}, follow=True)
        self.assertEqual(Supply.objects.count(), 0)


class SupplySearchTest(TestCase):
    """耗材搜索筛选测试"""

    def setUp(self):
        self.user = User.objects.create_user('u', password='p')
        UserProfile.objects.create(user=self.user, role='user')
        self.cat1 = Category.objects.create(name='分类A')
        self.cat2 = Category.objects.create(name='分类B')
        Supply.objects.create(item_code='SRCH-001', name='烧杯大号', category=self.cat1, specification='500mL', quantity=30, safety_stock=10)
        Supply.objects.create(item_code='SRCH-002', name='烧杯小号', category=self.cat1, specification='100mL', quantity=5, safety_stock=10)
        Supply.objects.create(item_code='SRCH-003', name='离心机', category=self.cat2, specification='台式', quantity=2, safety_stock=3)
        self.client.login(username='u', password='p')

    def test_search_by_keyword(self):
        url = reverse('inventory:supply_list') + '?keyword=烧杯'
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['page_obj'].paginator.count, 2)

    def test_filter_by_category(self):
        url = reverse('inventory:supply_list') + f'?category={self.cat2.id}'
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['page_obj'].paginator.count, 1)

    def test_filter_low_stock(self):
        url = reverse('inventory:supply_list') + '?low_stock_only=on'
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        items = list(response.context['page_obj'].object_list)
        for s in items:
            self.assertTrue(s.quantity <= s.safety_stock)


class ReservationWorkflowTest(TestCase):
    """预约工作流完整测试"""

    def setUp(self):
        self.admin = User.objects.create_user('adm', password='p', is_staff=True, is_superuser=True)
        self.user = User.objects.create_user('usr', password='p')
        UserProfile.objects.create(user=self.admin, role='admin')
        UserProfile.objects.create(user=self.user, role='user')
        self.cat = Category.objects.create(name='流程测试')
        self.supply = Supply.objects.create(
            item_code='WF-001', name='流程耗材', category=self.cat,
            quantity=20, safety_stock=5, unit='个',
        )

    def test_complete_workflow(self):
        """完整流程：预约 -> 审批 -> 领用 -> 归还"""
        c = Client()

        # 1. 用户提交预约
        c.login(username='usr', password='p')
        reserve_url = reverse('inventory:reservation_create', args=[self.supply.id])
        r = c.post(reserve_url, {'quantity': 5, 'purpose': '完整流程测试'})
        self.assertEqual(r.status_code, 302)
        reservation = Reservation.objects.get(user=self.user)
        self.assertEqual(reservation.status, 'pending')

        # 2. 管理员批准
        c.logout()
        c.login(username='adm', password='p')
        approve_url = reverse('inventory:reservation_approve', args=[reservation.id])
        r = c.post(approve_url, {'comment': '同意申请'})
        reservation.refresh_from_db()
        self.assertEqual(reservation.status, 'approved')

        # 3. 管理员确认领用
        pick_url = reverse('inventory:reservation_pick', args=[reservation.id])
        r = c.post(pick_url)
        reservation.refresh_from_db()
        self.assertEqual(reservation.status, 'picked')
        self.supply.refresh_from_db()
        self.assertEqual(self.supply.quantity, 15)

        # 4. 管理员确认归还
        return_url = reverse('inventory:reservation_return', args=[reservation.id])
        r = c.post(return_url)
        reservation.refresh_from_db()
        self.assertEqual(reservation.status, 'returned')
        self.supply.refresh_from_db()
        self.assertEqual(self.supply.quantity, 20)

        # 5. 验证操作日志
        log_actions = OperationLog.objects.values_list('action', flat=True)
        self.assertIn('reservation_create', log_actions)
        self.assertIn('reservation_approve', log_actions)
        self.assertIn('reservation_pick', log_actions)
        self.assertIn('reservation_return', log_actions)

    def test_reject_flow(self):
        c = Client()
        c.login(username='usr', password='p')
        reserve_url = reverse('inventory:reservation_create', args=[self.supply.id])
        c.post(reserve_url, {'quantity': 3, 'purpose': '将被驳回'})
        reservation = Reservation.objects.get(user=self.user)

        c.logout()
        c.login(username='adm', password='p')
        reject_url = reverse('inventory:reservation_reject', args=[reservation.id])
        r = c.post(reject_url, {'comment': '数量过多，请减少申请量'})
        reservation.refresh_from_db()
        self.assertEqual(reservation.status, 'rejected')
        self.assertEqual(reservation.review_comment, '数量过多，请减少申请量')

    def test_user_cancel_reservation(self):
        c = Client()
        c.login(username='usr', password='p')
        reserve_url = reverse('inventory:reservation_create', args=[self.supply.id])
        c.post(reserve_url, {'quantity': 2, 'purpose': '将被取消'})
        reservation = Reservation.objects.get(user=self.user)

        cancel_url = reverse('inventory:reservation_cancel', args=[reservation.id])
        r = c.post(cancel_url)
        reservation.refresh_from_db()
        self.assertEqual(reservation.status, 'cancelled')
