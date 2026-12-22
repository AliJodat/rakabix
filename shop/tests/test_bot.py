from datetime import timedelta
from io import BytesIO, StringIO
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, Mock, patch

import requests
from django.core.management import call_command, CommandError
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from PIL import Image

from shop import bale, bot
from shop.models import BotState, Category, Cursor, Order, Product, Status

MANAGER = 5100000001


def update(index, text='', uid=MANAGER, chat_type='private', chat_id=None, **message):
    return {'update_id': index, 'message': {
        'from': {'id': uid}, 'text': text, **message,
        'chat': {'id': uid if chat_id is None else chat_id, 'type': chat_type}}}


def purchase(**fields):
    values = dict(name='نام خریدار', address='نشانی خریدار', phone='09123456789', total=65000,
                  expires=timezone.now() + timedelta(minutes=20), status=Status.PAID)
    return Order.objects.create(**{**values, **fields})


@override_settings(BALE_ADMIN_IDS={MANAGER})
class BotTests(TestCase):
    index = 0

    def say(self, text='', **kwargs):
        self.index += 1
        return bot.consume(update(self.index, text, **kwargs))

    def test_private_id_is_not_a_login_and_groups_are_ignored(self):
        uid, text, rows = self.say('/id', uid=22)
        self.assertEqual((uid, rows), (22, []))
        self.assertIn('22', text)
        self.assertIsNone(self.say('/id', chat_type='group'))
        self.assertIsNone(self.say(bot.ADD, chat_type='channel'))
        self.assertIsNone(self.say(bot.ORDERS, chat_id=22))
        self.assertIsNone(self.say(bot.REPORT, uid=22))
        self.assertFalse(BotState.objects.exists())
        self.assertEqual(self.say('/start')[2], bot.MAIN)
        self.assertEqual(Cursor.objects.get().offset, self.index + 1)

    def test_invalid_input_then_confirm_exactly_once(self):
        for text in (bot.ADD, 'سرویس دوچرخه', 'خدمات تعمیرات', '۹۹۹', 'هزار'):
            self.say(text)
        self.assertEqual(BotState.objects.get().data['field'], 'price')
        for text in ('۲۵۰٬۰۰۰', '٣', bot.SKIP, bot.SKIP):
            self.say(text)
        self.assertFalse(Product.objects.exists())
        self.assertIn('منتشر شد', self.say(bot.CONFIRM)[1])
        self.assertIsNone(bot.consume(update(self.index, bot.CONFIRM)))
        self.assertIsNone(bot.consume(update(self.index - 2, bot.ADD)))
        p = Product.objects.get()
        self.assertEqual((p.price, p.stock, p.category), (250000, 3, Category.SERVICE))
        self.assertContains(self.client.get('/?c=service'), p.name)
        self.assertEqual(BotState.objects.get().data, {})

    def test_expired_or_cancelled_draft_cannot_publish(self):
        for text in (bot.ADD, 'کلاه', 'لوازم جانبی', '۱۲۳۴۵', '۱', bot.SKIP, bot.SKIP):
            self.say(text)
        BotState.objects.update(updated=timezone.now() - timedelta(minutes=31))
        self.assertEqual(self.say(bot.CONFIRM)[2], bot.MAIN)
        self.say(bot.ADD)
        self.say('/cancel')
        self.say(bot.CONFIRM)
        self.assertFalse(Product.objects.exists())

    def test_stock_reservation_and_stale_edit_protected(self):
        p = Product.objects.create(name='تایر', category=Category.PART, stock=5, reserved=2, price=62000)
        for text in (bot.ITEMS, f'#{p.pk}', 'موجودی'):
            self.say(text)
        self.assertIn('رزرو', self.say('۱')[1])
        Product.objects.filter(pk=p.pk).update(stock=4, reserved=1)
        self.assertIn('موجودی تغییر کرده', self.say('۶')[1])
        p.refresh_from_db()
        self.assertEqual((p.stock, p.reserved), (4, 1))
        self.say('موجودی')
        self.say('۶')
        self.say('قیمت')
        self.say('68,000')
        p.refresh_from_db()
        self.assertEqual((p.free, p.price), (5, 68000))

    def test_visibility_and_confirmed_archive_hide_product_without_deleting(self):
        p = Product.objects.create(name='زنجیر', category=Category.PART, stock=3, price=21000)
        self.say(bot.ITEMS)
        self.say(str(p.pk))
        self.say('مخفی کردن')
        self.assertNotContains(self.client.get('/'), p.name)
        self.say('نمایش')
        self.assertContains(self.client.get('/'), p.name)
        self.say(bot.ARCHIVE)
        self.say(bot.BACK)
        p.refresh_from_db()
        self.assertFalse(p.archived)
        self.say(bot.ARCHIVE)
        self.say('تأیید بایگانی')
        p.refresh_from_db()
        self.assertTrue(p.archived)
        self.assertFalse(p.visible)
        self.assertEqual(self.client.get(f'/product/{p.pk}/').status_code, 404)

    @patch('shop.bale.requests.get')
    @patch('shop.bale.requests.post')
    def test_photo_is_downloaded_after_confirmation_and_reencoded(self, post, get):
        tmp = self.enterContext(TemporaryDirectory())
        self.enterContext(override_settings(MEDIA_ROOT=tmp))
        buf = BytesIO()
        Image.new('RGB', (1800, 900), 'green').save(buf, format='PNG')
        response = MagicMock()
        response.iter_content.return_value = [buf.getvalue()]
        get.return_value.__enter__.return_value = response
        post.return_value = Mock(status_code=200, **{'json.return_value': {
            'ok': True, 'result': {'file_path': 'products/image 1.png'}}})
        for text in (bot.ADD, 'پرچم', 'لوازم جانبی', '۴۰۰۰۰', '۴', 'شرح'):
            self.say(text)
        self.say(photo=[{'file_id': 'thumbnail'}, {'file_id': 'original'}])
        post.assert_not_called()
        self.say(bot.CONFIRM)
        self.assertEqual(post.call_args.kwargs['json'], {'file_id': 'original'})
        self.assertTrue(get.call_args.args[0].endswith('/products/image%201.png'))
        self.assertFalse(get.call_args.kwargs['allow_redirects'])
        item = Product.objects.get()
        with Image.open(item.photo.path) as saved:
            self.assertEqual((saved.format, saved.size), ('WEBP', (1400, 700)))

    def test_invalid_photo_response_cancels_publish(self):
        for text in (bot.ADD, 'کلاه', 'لوازم جانبی', '۲۹۰۰۰', '۲', bot.SKIP):
            self.say(text)
        self.say(photo=[{'file_id': 'unavailable'}])
        with patch('shop.bale.call', return_value=None):
            self.assertIn('ذخیره نشد', self.say(bot.CONFIRM)[1])
        self.assertFalse(Product.objects.exists())

    def test_order_progress_and_public_tracking(self):
        o = purchase()
        listing = self.say(bot.ORDERS)[1]
        self.assertIn('آزمایشی', listing)
        self.assertNotIn(o.phone, listing)
        self.assertIn(o.phone, self.say(str(o.pk))[1])
        for text in ('شروع آماده‌سازی', 'شروع آماده‌سازی', 'ثبت رهگیری', 'ABC-501'):
            self.say(text)
        o.refresh_from_db()
        self.assertEqual((o.status, o.tracking), (Status.PACK, 'ABC-501'))
        self.say('تحویل یا ارسال شد')
        o.refresh_from_db()
        self.assertEqual(o.status, Status.DONE)
        self.assertContains(self.client.get(f'/order/{o.ticket}/'), o.tracking)

    def test_unpaid_orders_cannot_be_dispatched(self):
        purchase(status=Status.DONE)
        o = purchase(status=Status.WAIT)
        for text in (bot.ORDERS, str(o.pk), 'شروع آماده‌سازی', 'تحویل یا ارسال شد', 'ثبت رهگیری', 'fake'):
            self.say(text)
        o.refresh_from_db()
        self.assertEqual((o.status, o.tracking), (Status.WAIT, ''))


@override_settings(BALE_TOKEN='placeholder', BALE_ADMIN_IDS={MANAGER})
class WorkerTests(TransactionTestCase):
    @patch('shop.bale.requests.post')
    def test_one_poll_sends_keyboard_and_uses_saved_offset(self, post):
        def reply(result):
            return Mock(status_code=200, **{'json.return_value': {'ok': True, 'result': result}})
        post.side_effect = [reply([update(31, '/start')]), reply({}), reply([])]
        call_command('worker', once=True)
        call_command('worker', once=True)
        first, send, last = post.call_args_list
        self.assertEqual(first.kwargs['json']['offset'], 0)
        self.assertTrue(send.args[0].endswith('/sendMessage'))
        payload = send.kwargs['json']
        self.assertEqual(payload['chat_id'], MANAGER)
        self.assertEqual(payload['reply_markup']['keyboard'][0][0]['text'], bot.ADD)
        self.assertEqual(last.kwargs['json']['offset'], 32)

    @patch('shop.bale.call')
    def test_notification_retries_without_customer_details(self, call):
        o = purchase()
        call.side_effect = [bale.BaleError(), [], {}, [], []]
        call_command('worker', once=True, stderr=StringIO())
        o.refresh_from_db()
        self.assertFalse(o.notified)
        call_command('worker', once=True)
        call_command('worker', once=True)
        o.refresh_from_db()
        self.assertTrue(o.notified)
        notices = [c.kwargs for c in call.call_args_list if c.args == ('sendMessage',)]
        self.assertEqual(len(notices), 2)
        self.assertEqual(notices[1]['chat_id'], MANAGER)
        for detail in (o.name, o.phone, o.address, str(o.ticket)):
            self.assertNotIn(detail, notices[1]['text'])

    @override_settings(BALE_TOKEN='')
    @patch('shop.bale.call')
    def test_without_token_worker_still_expires_holds(self, call):
        o = purchase(status=Status.WAIT, expires=timezone.now() - timedelta(seconds=1))
        call_command('worker', once=True, stderr=StringIO())
        o.refresh_from_db()
        self.assertEqual(o.status, Status.EXPIRED)
        call.assert_not_called()

    @patch('shop.bale.requests.post', side_effect=requests.Timeout('URL containing placeholder'))
    def test_poll_error_does_not_print_bot_token(self, post):
        with self.assertRaises(CommandError) as error:
            call_command('worker', once=True)
        self.assertNotIn('placeholder', str(error.exception))
