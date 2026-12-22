from datetime import timedelta
from unittest.mock import Mock, patch
from uuid import uuid4

import requests
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from shop import gateway, sales
from shop.models import Category, Order, Product, Status


def response(data=None, errors=None, status=200):
    return Mock(status_code=status, **{'json.return_value': {'data': data or [], 'errors': errors or []}})


@override_settings(SHIPPING_TOMAN=12000, SITE_URL='https://shop.example.com',
                   ZARINPAL_MERCHANT_ID='test-merchant', ZARINPAL_SANDBOX=True)
class CheckoutTests(TestCase):
    authority = 'S' + '1' * 35
    customer = {'name': 'خریدار نمونه', 'phone': '۰۹۱۲۳۴۵۶۷۸۹', 'address': 'شهر نمونه، خیابان نمونه، پلاک یک'}

    def setUp(self):
        self.bike = Product.objects.create(name='دوچرخه', category=Category.BIKE, price=4900000, stock=2)
        self.service = Product.objects.create(name='بازبینی', category=Category.SERVICE, price=350000, stock=1)
        self.post = self.enterContext(patch('shop.gateway.requests.post'))
        self.post.return_value = response({'code': 100, 'authority': self.authority})

    def add(self, item, action='add'):
        return self.client.post(reverse('change', args=[item.pk]), {'action': action})

    def form(self):
        page = self.client.get('/checkout/')
        self.assertEqual(page.status_code, 200)
        return {**self.customer, 'ticket': page.context['ticket']}

    def start(self):
        self.add(self.bike)
        r = self.client.post('/checkout/', self.form())
        self.assertRedirects(r, f'https://sandbox.zarinpal.com/pg/StartPay/{self.authority}', fetch_redirect_response=False)
        return Order.objects.get()

    def callback(self, o, status='OK', authority=None):
        return self.client.get(reverse('callback', args=[o.ticket]),
                               {'Authority': authority or self.authority, 'Status': status})

    def stock(self, stock, reserved):
        self.bike.refresh_from_db()
        self.assertEqual((self.bike.stock, self.bike.reserved), (stock, reserved))

    def expire(self, o):
        o.expires = timezone.now() - timedelta(minutes=1)
        o.save(update_fields=['expires'])
        sales.expire_holds()
        o.refresh_from_db()

    def test_cart_csrf_quantity_and_hidden_product(self):
        url = reverse('change', args=[self.bike.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(Client(enforce_csrf_checks=True).post(url, {'action': 'add'}).status_code, 403)
        for _ in range(3):
            self.add(self.bike)
        self.assertEqual(self.client.session['cart'], {str(self.bike.pk): 2})
        self.add(self.bike, 'less')
        self.assertEqual(self.client.get('/cart/').context['total'], self.bike.price + 12000)
        Product.objects.filter(pk=self.bike.pk).update(archived=True)
        self.assertEqual(self.add(self.bike).status_code, 404)
        self.assertContains(self.client.get('/cart/'), 'سبد شما خالی است')
        self.assertEqual(self.client.session['cart'], {})

    @override_settings(ZARINPAL_MERCHANT_ID='')
    def test_missing_credentials_never_reserve(self):
        self.add(self.bike)
        page = self.client.post('/checkout/', self.form())
        self.assertContains(page, 'درگاه پرداخت هنوز فعال نشده')
        self.assertFalse(Order.objects.exists())
        self.post.assert_not_called()
        self.stock(2, 0)

    def test_price_or_item_name_change_invalidates_quote(self):
        self.add(self.bike)
        for edit in ({'price': 4200000}, {'name': 'مدل دیگری'}):
            form = self.form()
            Product.objects.filter(pk=self.bike.pk).update(**edit)
            self.assertRedirects(self.client.post('/checkout/', form), '/cart/')
        self.assertFalse(Order.objects.exists())
        self.post.assert_not_called()

    def test_physical_goods_require_address_and_valid_phone(self):
        self.add(self.bike)
        form = self.form()
        r = self.client.post('/checkout/', {**form, 'address': '', 'phone': '555'})
        self.assertEqual(set(r.context['form'].errors), {'phone', 'address'})
        self.post.assert_not_called()

    def test_service_only_has_no_shipping_or_address(self):
        self.add(self.service)
        form = self.form()
        del form['address']
        self.assertEqual(self.client.post('/checkout/', form).status_code, 302)
        o = Order.objects.get()
        self.assertEqual((o.total, o.shipping, o.address), (self.service.price, 0, ''))
        self.service.refresh_from_db()
        self.assertEqual(self.service.free, 0)

    def test_quantity_conflict_rolls_back_entire_mixed_cart(self):
        self.add(self.bike)
        self.add(self.service)
        form = self.form()
        Product.objects.filter(pk=self.service.pk).update(stock=0)
        self.assertRedirects(self.client.post('/checkout/', form), '/cart/')
        self.stock(2, 0)
        self.assertFalse(Order.objects.exists())
        self.post.assert_not_called()

    def test_payment_amount_comes_from_db_and_is_verified_in_rials_once(self):
        self.add(self.bike)
        self.add(self.service)
        form = {**self.form(), 'total': 1, 'price': 1, 'shipping': 0}
        self.client.post('/checkout/', form)
        o = Order.objects.get()
        self.assertEqual(o.phone, '09123456789')
        self.assertEqual(o.total, self.bike.price + self.service.price + 12000)
        self.assertEqual(o.lines.count(), 2)
        payload = self.post.call_args.kwargs['json']
        self.assertEqual((payload['amount'], payload['currency']), (o.total * 10, 'IRR'))
        self.assertEqual(payload['callback_url'], f'https://shop.example.com/payment/callback/{o.ticket}/')
        self.stock(2, 1)
        self.assertEqual(self.client.session['cart'], {})
        self.client.post('/checkout/', form)
        self.assertEqual(Order.objects.count(), 1)
        self.post.return_value = response({'code': 100, 'ref_id': 87654})
        self.callback(o)
        self.callback(o)
        self.assertEqual(self.post.call_count, 2)
        self.assertTrue(self.post.call_args.args[0].endswith('/verify.json'))
        self.assertEqual(self.post.call_args.kwargs['json']['amount'], o.total * 10)
        self.assertEqual(self.post.call_args.kwargs['json']['authority'], o.authority)
        self.stock(1, 0)
        self.service.refresh_from_db()
        self.assertEqual((self.service.stock, self.service.reserved), (0, 0))
        o.refresh_from_db()
        self.assertEqual((o.status, o.ref), (Status.PAID, '87654'))
        receipt = self.client.get(reverse('receipt', args=[o.ticket]))
        self.assertContains(receipt, '87654')
        self.assertNotContains(receipt, o.phone)
        self.assertNotContains(receipt, o.address)
        self.assertIn('no-store', receipt.headers['Cache-Control'])

    def test_fake_callback_or_cancel_does_not_authorize_or_release(self):
        o = self.start()
        self.assertEqual(self.callback(o, authority='other').status_code, 404)
        self.callback(o, status='NOK')
        self.post.assert_called_once()
        self.post.return_value = response(errors={'code': -51}, status=422)
        self.callback(o)
        o.refresh_from_db()
        self.assertEqual(o.status, Status.WAIT)
        self.stock(2, 1)

    def test_request_error_releases_and_preserves_cart(self):
        self.add(self.bike)
        self.post.side_effect = requests.Timeout
        self.assertRedirects(self.client.post('/checkout/', self.form()), '/checkout/')
        self.assertEqual(Order.objects.get().status, Status.EXPIRED)
        self.stock(2, 0)
        self.assertTrue(self.client.session['cart'])

    def test_expired_hold_with_unknown_outcome_keeps_stock_not_payment_link(self):
        o = self.start()
        self.post.return_value = response(status=503)
        self.expire(o)
        self.assertTrue(o.verify_after > timezone.now())
        self.assertLess(o.expires, timezone.now())
        self.stock(2, 1)
        receipt = reverse('receipt', args=[o.ticket])
        self.assertNotContains(self.client.get(receipt), 'ادامه پرداخت')
        sales.expire_holds()
        self.assertEqual(self.post.call_count, 2)
        self.post.return_value = response({'code': 101, 'ref_id': 42})
        self.client.post(receipt)
        o.refresh_from_db()
        self.assertEqual(o.status, Status.PAID)
        self.assertIsNone(o.verify_after)
        self.stock(1, 0)

    def test_late_payment_requires_manual_refund_not_double_sale(self):
        o = self.start()
        self.post.return_value = response(errors={'code': -51}, status=400)
        self.expire(o)
        self.assertEqual(o.status, Status.EXPIRED)
        self.stock(2, 0)
        self.post.return_value = response({'code': 100, 'ref_id': 551})
        self.callback(o)
        o.refresh_from_db()
        self.assertEqual(o.status, Status.REVIEW)
        self.stock(2, 0)
        self.assertFalse(sales.advance(o.pk, Status.PAID))
        self.assertTrue(sales.advance(o.pk, Status.REVIEW))
        self.callback(o)
        o.refresh_from_db()
        self.assertEqual(o.status, Status.REFUNDED)
        self.stock(2, 0)

    def test_invalid_gateway_payload_is_not_proof_of_payment(self):
        o = self.start()
        for data in ({'code': 100}, {'code': 10, 'ref_id': 22}, {'code': -99},
                     {'code': 100, 'ref_id': '0'}, {'code': 101, 'ref_id': {'value': 4}},
                     {'code': 100, 'ref_id': '4' * 81}):
            self.post.return_value = response(data)
            with self.assertRaises(gateway.GatewayError):
                sales.reconcile(o)
        self.stock(2, 1)

    def test_ticket_cannot_be_reused_or_taken_from_another_cart(self):
        self.add(self.bike)
        form = self.form()
        self.client.post('/checkout/', {**form, 'ticket': str(uuid4())})
        self.post.assert_not_called()
        self.client.post('/checkout/', form)
        self.assertEqual(Order.objects.count(), 1)
