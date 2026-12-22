from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import Permission, User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from shop import bot, reports
from shop.models import Category, Product, Order, Status
from shop.templatetags.shopfmt import money


class AdminTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('staff', is_staff=True)
        self.product = Product.objects.create(name='زین نمونه', category=Category.PART,
                                              stock=6, reserved=4, price=150000)
        self.product_url = reverse('admin:shop_product_change', args=[self.product.pk])
        self.orders_url = reverse('admin:shop_order_changelist')
        self.client.force_login(self.user)

    def allow(self, *names):
        self.user.user_permissions.add(*Permission.objects.filter(content_type__app_label='shop', codename__in=names))

    def order(self, status=Status.PAID, **kwargs):
        fields = dict(name='مشتری نمونه', phone='09123456789', total=150000, sandbox=False,
                      status=status, expires=timezone.now() + timedelta(minutes=5))
        return Order.objects.create(**{**fields, **kwargs})

    def test_report_excludes_sandbox_old_and_unpaid_sales(self):
        self.order(sandbox=True, total=9000000)
        self.order(status=Status.WAIT, verify_after=timezone.now())
        self.order(status=Status.REVIEW)
        self.order(status=Status.REFUNDED)
        self.order(status=Status.PACK, total=210000, shipping=60000)
        self.order(status=Status.DONE)
        old = self.order()
        Order.objects.filter(pk=old.pk).update(created=timezone.now() - timedelta(days=1))
        self.assertEqual(reports.order_summary(), {
            'sales': 360000, 'count': 2, 'pending': 1, 'packing': 1, 'review': 1, 'delayed': 1})
        report = bot.report_text()
        self.assertIn(money(360000), report)
        self.assertIn(self.product.name, report)
        self.assertNotIn(old.phone, report)

    def test_low_stock_uses_free_units_and_ignores_hidden_products(self):
        for fields in ({'visible': False, 'stock': 1}, {'archived': True, 'stock': 0}, {'stock': 3}):
            Product.objects.create(name='لوازم', category=Category.GEAR, price=120000, **fields)
        self.assertEqual(list(reports.low_stock()), [self.product])

    def test_dashboard_respects_permissions_and_links_to_delayed_orders(self):
        delayed = self.order(status=Status.WAIT, verify_after=timezone.now())
        self.order(status=Status.WAIT, verify_after=timezone.now(), sandbox=True)
        self.order()
        self.allow('view_product')
        page = self.client.get('/admin/')
        self.assertContains(page, self.product.name)
        self.assertNotContains(page, 'فروش امروز')
        self.assertEqual(self.client.get(self.orders_url).status_code, 403)
        self.allow('view_order')
        page = self.client.get('/admin/')
        self.assertContains(page, money(150000))
        self.assertContains(page, 'verify_after__isempty=0')
        filtered = self.client.get(self.orders_url, {'sandbox__exact': '0', 'verify_after__isempty': '0'})
        self.assertEqual(filtered.status_code, 200)
        self.assertEqual(list(filtered.context['cl'].queryset), [delayed])

    def test_read_only_user_cannot_run_actions(self):
        self.allow('view_order', 'view_product')
        o = self.order()
        self.client.post(self.orders_url, {'action': 'prepare', '_selected_action': [o.pk]})
        self.client.post(reverse('admin:shop_product_changelist'), {
            'action': 'archive', '_selected_action': [self.product.pk]})
        o.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(o.status, Status.PAID)
        self.assertFalse(self.product.archived)

    def test_admin_actions_follow_payment_state(self):
        self.allow('change_order')
        paid = self.order()
        review = self.order(Status.REVIEW)
        waiting = self.order(Status.WAIT)
        for action in ('finish', 'prepare', 'prepare', 'refund_record'):
            r = self.client.post(self.orders_url, {
                'action': action, '_selected_action': [paid.pk, review.pk, waiting.pk]})
            self.assertEqual(r.status_code, 302)
        for o, status in ((paid, Status.PACK), (review, Status.REFUNDED), (waiting, Status.WAIT)):
            o.refresh_from_db()
            self.assertEqual(o.status, status)

    @patch('shop.admin.sales.reconcile')
    def test_admin_verify_limits_requests_to_five(self, reconcile):
        self.allow('change_order')
        orders = [self.order(Status.WAIT).pk for _ in range(7)]
        self.client.post(self.orders_url, {'action': 'verify', '_selected_action': orders})
        self.assertEqual(reconcile.call_count, 5)

    def test_form_protects_reserved_and_recently_sold_stock(self):
        self.allow('change_product')
        p = self.product
        page = self.client.get(self.product_url)
        self.assertContains(page, 'name="stock_snapshot"')
        form = dict(name=p.name, category=p.category, price=p.price, stock_snapshot=p.stock, visible='on')
        invalid = self.client.post(self.product_url, {**form, 'stock': 3})
        self.assertContains(invalid, 'رزروهای فعال')
        Product.objects.filter(pk=p.pk).update(stock=5, reserved=3)
        stale = self.client.post(self.product_url, {**form, 'stock': 6, 'price': 123000})
        self.assertContains(stale, 'از زمان باز شدن فرم')
        p.refresh_from_db()
        self.assertEqual((p.stock, p.reserved, p.price), (5, 3, 150000))
        fresh = self.client.post(self.product_url, {**form, 'stock_snapshot': 5, 'stock': 8, 'price': 123000})
        self.assertEqual(fresh.status_code, 302)
        p.refresh_from_db()
        self.assertEqual((p.stock, p.reserved, p.price), (8, 3, 123000))
