"""
端到端验证脚本：
1. 管理员验证所有管理员页面（404修复验证）
2. 普通用户提交预约 → 管理员批准 → 确认领用
3. 普通用户申请归还 → 管理员确认归还+验证库存加回
"""
import os
import sys
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'lab_management.settings')
django.setup()

from django.test import Client
from django.contrib.auth import get_user_model
from lab_management.inventory.models import Supply, Reservation, Category, UserProfile

User = get_user_model()
client = Client()

print("="*70)
print("端到端验证开始")
print("="*70)

# 重置数据库到干净状态
print("\n[初始化] 重置测试数据...")
from django.core.management import call_command
call_command('init_test_data', '--reset', verbosity=0)
print("✓ 初始化完成")

def check(desc, ok, detail=""):
    mark = "✅" if ok else "❌"
    print(f"  {mark} {desc}" + (f" - {detail}" if detail else ""))
    return ok

results = []

# ============================================================
# 一、管理员页面404修复验证
# ============================================================
print("\n一、管理员登录并验证所有管理员页面")
client.login(username='admin', password='admin123')
admin_pages = [
    ('/admin/supplies/', '库存管理'),
    ('/admin/reservations/', '预约审批'),
    ('/admin/supplies/import-csv/', 'CSV导入'),
    ('/admin/low-stock/', '低库存提醒'),
    ('/admin/logs/', '操作日志'),
    ('/admin/categories/', '分类管理'),
]
for url, name in admin_pages:
    r = client.get(url)
    ok = r.status_code == 200
    results.append(check(f"管理员访问{name}", ok, f"status={r.status_code}"))

# 验证 Django 原生 Admin 已迁移到 django-admin/
r = client.get('/admin/')  # 现在这是自定义路由前缀
# 如果404说明没被Django原生Admin拦截
results.append(check("Django原生Admin路径已迁移到/django-admin/",
                     client.get('/django-admin/').status_code in (200, 302),
                     f"/django-admin status={client.get('/django-admin/').status_code}"))

client.logout()

# ============================================================
# 二、普通用户预约流程
# ============================================================
print("\n二、普通用户预约流程")
client.login(username='user1', password='user123')

# 验证普通用户无法访问管理员页面（权限隔离）
r = client.get('/admin/supplies/')
results.append(check("普通用户权限隔离(不能进管理员页面)", r.status_code in (302, 403), f"status={r.status_code}"))

# 2.1 提交预约
supply = Supply.objects.get(item_code='GLS-001')
original_qty = supply.quantity  # 50
print(f"  玻璃烧杯原始库存: {original_qty}")

r = client.post(f'/supplies/{supply.pk}/reserve/', {
    'quantity': 10,
    'purpose': '细菌培养实验',
})
# 表单提交后通常重定向到我的预约
results.append(check("提交预约请求", r.status_code in (200, 302), f"status={r.status_code}"))

# 验证预约是否成功创建
reservations = Reservation.objects.filter(user__username='user1', supply=supply)
results.append(check("预约记录已创建", reservations.exists(),
                     f"count={reservations.count()}"))

reservation = reservations.latest('id')
results.append(check("预约状态为待审批(pending)", reservation.status == 'pending',
                     f"status={reservation.status}"))

client.logout()

# ============================================================
# 三、管理员批准 + 确认领用
# ============================================================
print("\n三、管理员批准和确认领用")
client.login(username='admin', password='admin123')

# 3.1 批准
r = client.post(f'/admin/reservations/{reservation.pk}/review/', {
    'action': 'approve',
    'comment': '批准',
})
results.append(check("管理员批准请求", r.status_code in (200, 302), f"status={r.status_code}"))

reservation.refresh_from_db()
results.append(check("预约状态为已批准待领用(approved)", reservation.status == 'approved',
                     f"status={reservation.status}"))

# 3.2 确认领用
r = client.post(f'/admin/reservations/{reservation.pk}/pick/')
results.append(check("管理员确认领用请求", r.status_code in (200, 302), f"status={r.status_code}"))

reservation.refresh_from_db()
results.append(check("预约状态为已领用(picked)", reservation.status == 'picked',
                     f"status={reservation.status}"))

supply.refresh_from_db()
expected_qty = original_qty - 10
results.append(check(f"库存扣减正确（{original_qty}-10={expected_qty}）",
                     supply.quantity == expected_qty,
                     f"实际={supply.quantity}"))

client.logout()

# ============================================================
# 四、普通用户申请归还
# ============================================================
print("\n四、普通用户申请归还（验证归还入口存在）")
client.login(username='user1', password='user123')

# 先查看我的预约页面，确认页面显示"申请归还"入口
r = client.get('/my-reservations/')
has_return_btn = b'\xe7\x94\xb3\xe8\xaf\xb7\xe5\xbd\x92\xe8\xbf\x98' in r.content or '申请归还' in r.content.decode('utf-8', errors='ignore')
results.append(check("我的预约页面显示申请归还入口", has_return_btn,
                     "查看普通用户我的预约页面操作列"))

# 用户申请归还
r = client.post(f'/reservations/{reservation.pk}/request-return/')
results.append(check("普通用户申请归还请求", r.status_code in (200, 302), f"status={r.status_code}"))

reservation.refresh_from_db()
results.append(check("预约状态变为待确认归还(return_pending)",
                     reservation.status == 'return_pending',
                     f"status={reservation.status}"))

client.logout()

# ============================================================
# 五、管理员确认归还，验证库存加回
# ============================================================
print("\n五、管理员确认归还 + 验证库存加回")
client.login(username='admin', password='admin123')

# 管理员预约列表中能看到 return_pending 状态
r = client.get('/admin/reservations/')
has_return_pending = 'return_pending' in r.content.decode('utf-8', errors='ignore') or '待确认归还' in r.content.decode('utf-8', errors='ignore')
results.append(check("管理员预约列表显示待确认归还状态", has_return_pending))

# 管理员确认归还
r = client.post(f'/admin/reservations/{reservation.pk}/return/')
results.append(check("管理员确认归还请求", r.status_code in (200, 302), f"status={r.status_code}"))

reservation.refresh_from_db()
results.append(check("预约状态变为已归还(returned)",
                     reservation.status == 'returned',
                     f"status={reservation.status}"))

supply.refresh_from_db()
results.append(check(f"库存恢复正确（{expected_qty}+10={original_qty}）",
                     supply.quantity == original_qty,
                     f"实际={supply.quantity}"))

client.logout()

# ============================================================
# 结果汇总
# ============================================================
print("\n" + "="*70)
passed = sum(1 for r in results if r)
total = len(results)
print(f"验证结果: {passed}/{total} 项通过")
print("="*70)
if passed == total:
    print("\n🎉 全部验证通过！两个bug均已修复：")
    print("   1. 管理员登录后所有页面不再404")
    print("   2. 普通用户领用后有归还入口，完整归还流程工作正常")
    sys.exit(0)
else:
    print(f"\n⚠️  有 {total - passed} 项未通过")
    sys.exit(1)
