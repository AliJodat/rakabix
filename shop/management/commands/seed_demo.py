from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from shop.models import Product


class Command(BaseCommand):
    help = 'Add illustrative items for local UI testing only.'

    def handle(self, *args, **options):
        if not settings.DEBUG or settings.ZARINPAL_MERCHANT_ID:
            raise CommandError('Demo is only allowed in local debug mode without a gateway.')
        samples = [
            ('دوچرخه کوهستان تریل ۲۹', 'bike', 42900000, 3, 'دوچرخه کوهستان با چرخ ۲۹ اینچ، ترمز دیسکی و فریم آلومینیومی.'),
            ('کلاه ایمنی مدل Aero', 'gear', 1870000, 8, 'کلاه سبک با بند قابل تنظیم و منافذ گردش هوا.'),
            ('طبق قامه تک‌سینی ۳۲ دندانه', 'part', 3240000, 6, 'مناسب مسیرهای کوهستان؛ پیش از خرید سازگاری با دوچرخه را بررسی کنید.'),
            ('سرویس کامل دوچرخه', 'service', 690000, 5, 'تنظیم دنده، ترمز، بازبینی چرخ‌ها و روانکاری. هزینه قطعات جداگانه است.'),
        ]
        for name, category, price, stock, desc in reversed(samples):
            Product.objects.get_or_create(name=name, defaults=dict(category=category, price=price, stock=stock,
                description=desc + ' این مورد آزمایشی است.', featured=category == 'bike'))
