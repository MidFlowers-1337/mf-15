"""
初始化数据命令 - 创建测试账号、分类、耗材、预约等
使用方法: python manage.py init_test_data
"""
from django.core.management.base import BaseCommand
from django.contrib.auth.models import User
from django.db import transaction

from lab_management.inventory.models import (
    UserProfile, Category, Supply, Reservation,
)


class Command(BaseCommand):
    help = '初始化测试数据：创建管理员账号、普通用户账号、分类和耗材示例数据'

    def add_arguments(self, parser):
        parser.add_argument(
            '--reset',
            action='store_true',
            help='清除现有数据后重新初始化',
        )

    @transaction.atomic
    def handle(self, *args, **options):
        reset = options.get('reset', False)

        if reset:
            self.stdout.write(self.style.WARNING('正在清除现有数据...'))
            Reservation.objects.all().delete()
            Supply.objects.all().delete()
            Category.objects.all().delete()
            UserProfile.objects.all().delete()
            User.objects.filter(username__in=['admin', 'user1', 'user2']).delete()
            self.stdout.write(self.style.SUCCESS('现有数据已清除'))

        self.stdout.write('开始初始化测试数据...\n')

        admin_user, admin_created = User.objects.get_or_create(
            username='admin',
            defaults={
                'email': 'admin@lab.example.com',
                'is_staff': True,
                'is_superuser': True,
                'first_name': '系统',
                'last_name': '管理员',
            },
        )
        if admin_created:
            admin_user.set_password('admin123')
            admin_user.save()
            UserProfile.objects.create(user=admin_user, role='admin', phone='13800000001', department='实验室管理部')
            self.stdout.write(self.style.SUCCESS(f'✓ 创建管理员账号: admin / admin123'))
        else:
            self.stdout.write(self.style.WARNING(f'⚠ 管理员账号 admin 已存在，跳过创建'))
            UserProfile.objects.get_or_create(user=admin_user, defaults={'role': 'admin'})

        user1, user1_created = User.objects.get_or_create(
            username='user1',
            defaults={
                'email': 'user1@lab.example.com',
                'first_name': '张',
                'last_name': '三',
            },
        )
        if user1_created:
            user1.set_password('user123')
            user1.save()
            UserProfile.objects.create(user=user1, role='user', phone='13800000002', department='生物实验室')
            self.stdout.write(self.style.SUCCESS(f'✓ 创建普通用户账号: user1 / user123 （张三 - 生物实验室）'))
        else:
            self.stdout.write(self.style.WARNING(f'⚠ 用户账号 user1 已存在，跳过创建'))
            UserProfile.objects.get_or_create(user=user1, defaults={'role': 'user'})

        user2, user2_created = User.objects.get_or_create(
            username='user2',
            defaults={
                'email': 'user2@lab.example.com',
                'first_name': '李',
                'last_name': '四',
            },
        )
        if user2_created:
            user2.set_password('user123')
            user2.save()
            UserProfile.objects.create(user=user2, role='user', phone='13800000003', department='化学实验室')
            self.stdout.write(self.style.SUCCESS(f'✓ 创建普通用户账号: user2 / user123 （李四 - 化学实验室）'))
        else:
            self.stdout.write(self.style.WARNING(f'⚠ 用户账号 user2 已存在，跳过创建'))
            UserProfile.objects.get_or_create(user=user2, defaults={'role': 'user'})

        categories_data = [
            {'name': '玻璃器皿', 'description': '实验室常用玻璃仪器，如烧杯、试管、锥形瓶等'},
            {'name': '化学试剂', 'description': '各类化学分析试剂、标准品等'},
            {'name': '生物耗材', 'description': '移液枪头、离心管、培养皿等生物实验耗材'},
            {'name': '防护用品', 'description': '手套、口罩、护目镜、实验服等个人防护装备'},
            {'name': '电子配件', 'description': '电源适配器、连接线、传感器等电子实验配件'},
        ]

        categories = {}
        for cat_data in categories_data:
            cat, created = Category.objects.get_or_create(
                name=cat_data['name'],
                defaults={'description': cat_data['description']},
            )
            categories[cat.name] = cat
            if created:
                self.stdout.write(self.style.SUCCESS(f'✓ 创建分类: {cat.name}'))
            else:
                self.stdout.write(self.style.WARNING(f'⚠ 分类 {cat.name} 已存在，跳过创建'))

        supplies_data = [
            {
                'item_code': 'GLS-001', 'name': '玻璃烧杯',
                'category': '玻璃器皿', 'specification': '500mL',
                'unit': '个', 'quantity': 50, 'safety_stock': 15,
                'location': 'A区-玻璃柜-1层', 'description': '高硼硅玻璃材质，耐高温',
            },
            {
                'item_code': 'GLS-002', 'name': '玻璃试管',
                'category': '玻璃器皿', 'specification': '15mm×150mm',
                'unit': '支', 'quantity': 200, 'safety_stock': 50,
                'location': 'A区-玻璃柜-2层', 'description': '平口试管，耐高温',
            },
            {
                'item_code': 'GLS-003', 'name': '锥形瓶',
                'category': '玻璃器皿', 'specification': '250mL',
                'unit': '个', 'quantity': 30, 'safety_stock': 10,
                'location': 'A区-玻璃柜-1层', 'description': '带刻度锥形瓶',
            },
            {
                'item_code': 'CHE-001', 'name': '盐酸',
                'category': '化学试剂', 'specification': '分析纯 AR 500mL',
                'unit': '瓶', 'quantity': 25, 'safety_stock': 8,
                'location': 'B区-化学品柜-酸类', 'description': '浓度36%-38%，腐蚀性试剂',
            },
            {
                'item_code': 'CHE-002', 'name': '氢氧化钠',
                'category': '化学试剂', 'specification': '分析纯 AR 500g',
                'unit': '瓶', 'quantity': 15, 'safety_stock': 5,
                'location': 'B区-化学品柜-碱类', 'description': '片状固体，强腐蚀性',
            },
            {
                'item_code': 'CHE-003', 'name': '乙醇',
                'category': '化学试剂', 'specification': '无水乙醇 500mL',
                'unit': '瓶', 'quantity': 40, 'safety_stock': 10,
                'location': 'B区-易燃品柜', 'description': '99.7%无水乙醇，易燃',
            },
            {
                'item_code': 'BIO-001', 'name': '离心管',
                'category': '生物耗材', 'specification': '1.5mL 无菌',
                'unit': '盒', 'quantity': 100, 'safety_stock': 20,
                'location': 'C区-耗材架-1层', 'description': '500支/盒，灭菌包装',
            },
            {
                'item_code': 'BIO-002', 'name': '移液枪头',
                'category': '生物耗材', 'specification': '200μL 无菌',
                'unit': '盒', 'quantity': 50, 'safety_stock': 15,
                'location': 'C区-耗材架-2层', 'description': '96支/盒，适配多数移液器',
            },
            {
                'item_code': 'BIO-003', 'name': '细胞培养皿',
                'category': '生物耗材', 'specification': '90mm TC处理',
                'unit': '包', 'quantity': 20, 'safety_stock': 5,
                'location': 'C区-耗材架-3层', 'description': '10个/包，无菌包装',
            },
            {
                'item_code': 'PPE-001', 'name': '一次性乳胶手套',
                'category': '防护用品', 'specification': 'M号 无粉',
                'unit': '盒', 'quantity': 30, 'safety_stock': 10,
                'location': 'D区-防护用品柜', 'description': '100只/盒，食品级',
            },
            {
                'item_code': 'PPE-002', 'name': 'N95防护口罩',
                'category': '防护用品', 'specification': '头戴式',
                'unit': '盒', 'quantity': 15, 'safety_stock': 5,
                'location': 'D区-防护用品柜', 'description': '20只/盒，独立包装',
            },
            {
                'item_code': 'PPE-003', 'name': '护目镜',
                'category': '防护用品', 'specification': '防雾防冲击',
                'unit': '副', 'quantity': 8, 'safety_stock': 3,
                'location': 'D区-防护用品柜', 'description': '防护眼镜，PC镜片',
            },
            {
                'item_code': 'ELE-001', 'name': 'USB转串口线',
                'category': '电子配件', 'specification': 'CH340芯片 1.5m',
                'unit': '根', 'quantity': 5, 'safety_stock': 2,
                'location': 'E区-电子配件箱', 'description': 'RS232串口调试线',
            },
            {
                'item_code': 'ELE-002', 'name': '面包板',
                'category': '电子配件', 'specification': '830孔 MB-102',
                'unit': '块', 'quantity': 12, 'safety_stock': 4,
                'location': 'E区-电子配件箱', 'description': '免焊式实验面包板',
            },
        ]

        supply_count = 0
        for s_data in supplies_data:
            cat_name = s_data.pop('category')
            cat = categories.get(cat_name)
            if not cat:
                self.stdout.write(self.style.ERROR(f'✗ 耗材 {s_data["name"]} 的分类 {cat_name} 不存在，跳过'))
                continue
            s_data['category'] = cat
            obj, created = Supply.objects.get_or_create(
                item_code=s_data['item_code'],
                defaults=s_data,
            )
            if created:
                supply_count += 1
                self.stdout.write(self.style.SUCCESS(f'✓ 创建耗材: {obj.item_code} {obj.name} (库存:{obj.quantity})'))
            else:
                self.stdout.write(self.style.WARNING(f'⚠ 耗材 {obj.item_code} 已存在，跳过创建'))

        self.stdout.write(f'\n========== 初始化完成 ==========')
        self.stdout.write(self.style.SUCCESS(f'测试账号:'))
        self.stdout.write('  管理员: admin / admin123')
        self.stdout.write('  普通用户1: user1 / user123 (张三 - 生物实验室)')
        self.stdout.write('  普通用户2: user2 / user123 (李四 - 化学实验室)')
        self.stdout.write('')
        self.stdout.write(f'Django Admin后台: /admin/ (使用admin账号登录)')
        self.stdout.write('=================================\n')
