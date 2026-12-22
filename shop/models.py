from uuid import uuid4
from django.db import models
from django.core.validators import MinValueValidator, MaxValueValidator


class Category(models.TextChoices):
    BIKE = 'bike', 'دوچرخه'
    PART = 'part', 'قطعات'
    GEAR = 'gear', 'لوازم جانبی'
    SERVICE = 'service', 'خدمات تعمیرات'


class Product(models.Model):
    name = models.CharField('نام', max_length=120)
    category = models.CharField('دسته', max_length=12, choices=Category.choices)
    description = models.TextField('توضیحات و مشخصات', max_length=4000, blank=True)
    price = models.PositiveBigIntegerField('قیمت (تومان)', validators=[MinValueValidator(1000), MaxValueValidator(10**11)])
    stock = models.PositiveIntegerField('تعداد کل یا ظرفیت خدمت', validators=[MaxValueValidator(1000000)])
    reserved = models.PositiveIntegerField('رزرو در انتظار پرداخت', default=0, editable=False)
    photo = models.ImageField('عکس', upload_to='products/', blank=True)
    visible = models.BooleanField('نمایش در فروشگاه', default=True)
    featured = models.BooleanField('انتخاب ویژه', default=False)
    archived = models.BooleanField('بایگانی', default=False)

    class Meta:
        verbose_name = 'محصول یا خدمت'
        verbose_name_plural = 'محصولات و خدمات'
        ordering = ['-featured', '-id']
        constraints = [models.CheckConstraint(condition=models.Q(stock__gte=models.F('reserved')), name='stock_covers_holds')]

    @property
    def free(self):
        return self.stock - self.reserved

    @property
    def service(self):
        return self.category == Category.SERVICE

    def __str__(self):
        return self.name


class Status(models.TextChoices):
    WAIT = 'wait', 'در انتظار پرداخت'
    PAID = 'paid', 'پرداخت شده'
    PACK = 'pack', 'در حال آماده‌سازی'
    DONE = 'done', 'ارسال یا انجام شد'
    EXPIRED = 'expired', 'رزرو آزاد شده'
    REVIEW = 'review', 'پرداخت پس از آزادسازی؛ بررسی و استرداد'
    REFUNDED = 'refunded', 'استرداد ثبت شد'


class Order(models.Model):
    ticket = models.UUIDField(default=uuid4, unique=True, editable=False)
    created = models.DateTimeField('ثبت', auto_now_add=True)
    expires = models.DateTimeField('پایان رزرو')
    verify_after = models.DateTimeField('زمان استعلام مجدد بعد از خطای درگاه', null=True, blank=True)
    name = models.CharField('نام خریدار', max_length=100)
    phone = models.CharField('موبایل', max_length=11, db_index=True)
    address = models.CharField('نشانی و کد پستی', max_length=600, blank=True)
    note = models.CharField('توضیحات خریدار', max_length=500, blank=True)
    total = models.PositiveBigIntegerField('جمع (تومان)')
    shipping = models.PositiveBigIntegerField('ارسال (تومان)', default=0)
    status = models.CharField('وضعیت', max_length=12, choices=Status.choices, default=Status.WAIT, db_index=True)
    authority = models.CharField('شناسه درخواست', max_length=80, unique=True, null=True, blank=True)
    ref = models.CharField('مرجع پرداخت', max_length=80, blank=True)
    sandbox = models.BooleanField('پرداخت آزمایشی', default=True)
    notified = models.BooleanField(default=False)
    tracking = models.CharField('کد رهگیری یا توضیح تحویل', max_length=120, blank=True)

    class Meta:
        verbose_name = 'سفارش'
        verbose_name_plural = 'سفارش‌ها'
        ordering = ['-id']

    @property
    def paid(self):
        return self.status in (Status.PAID, Status.PACK, Status.DONE)

    def __str__(self):
        return f'#{self.pk} — {self.name}'


class Line(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='lines')
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    name = models.CharField('عنوان هنگام خرید', max_length=120)
    price = models.PositiveBigIntegerField('قیمت واحد (تومان)')
    qty = models.PositiveSmallIntegerField('تعداد')

    class Meta:
        verbose_name = 'ردیف'
        verbose_name_plural = 'اقلام سفارش'

    def __str__(self):
        return f'{self.name} × {self.qty}'


class BotState(models.Model):
    user = models.BigIntegerField(primary_key=True)
    data = models.JSONField(default=dict)
    updated = models.DateTimeField(auto_now=True)


class Cursor(models.Model):
    offset = models.BigIntegerField(default=0)
