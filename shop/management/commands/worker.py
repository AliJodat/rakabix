import time
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections
from shop import bale, bot, sales
from shop.models import Cursor, Order, Status


class Command(BaseCommand):
    help = 'One background process for reservation expiry, Bale updates and payment notifications.'

    def add_arguments(self, parser):
        parser.add_argument('--once', action='store_true', help='Process one batch and exit.')

    def handle(self, *args, **options):
        once = options['once']
        active = bool(settings.BALE_TOKEN)
        if not active:
            self.stderr.write('Bale is not configured. Only running reservation expiry.')
        check_at = 0
        while True:
            close_old_connections()
            if time.monotonic() >= check_at:
                sales.expire_holds()
                check_at = time.monotonic() + 45
            if not active:
                if once:
                    return
                time.sleep(15)
                continue
            try:
                if settings.BALE_ADMIN_IDS:
                    self.notify()
                cursor, _ = Cursor.objects.get_or_create(pk=1)
                updates = bale.call('getUpdates', offset=cursor.offset, limit=30, timeout=0 if once else 10)
                if not isinstance(updates, list):
                    raise bale.BaleError
                for update in updates:
                    result = bot.consume(update)
                    if result:
                        bale.send(*result)
                if once:
                    return
            except bale.BaleError:
                if once:
                    raise CommandError('Bale request failed.') from None
                self.stderr.write('Bale unavailable. Retrying shortly.')
                time.sleep(8)

    def notify(self):
        orders = Order.objects.filter(notified=False, status__in=[Status.PAID, Status.PACK, Status.DONE, Status.REVIEW])
        for order in orders.order_by('id')[:10]:
            sent = False
            prefix = 'آزمایشی | ' if order.sandbox else ''
            notice = f'{prefix}سفارش #{order.pk} | {order.get_status_display()}\nجزئیات در منوی سفارش‌ها'
            for uid in settings.BALE_ADMIN_IDS:
                try:
                    bale.call('sendMessage', chat_id=uid, text=notice)
                    sent = True
                except bale.BaleError:
                    self.stderr.write('Notification failed for a recipient.')
            if sent:
                order.notified = True
                order.save(update_fields=['notified'])
            else:
                break
