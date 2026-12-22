from datetime import timedelta
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from . import bale, reports, sales
from .forms import digits
from .models import Category, Product, Status, Order, BotState, Cursor
from .templatetags.shopfmt import money

ADD, ITEMS, ORDERS, HOME = 'افزودن محصول', 'مدیریت محصولات', 'سفارش‌ها', 'منوی اصلی'
NEXT, PREV, BACK = 'صفحه بعد', 'صفحه قبل', 'بازگشت'
CONFIRM, SKIP, ARCHIVE = 'تأیید انتشار', 'رد کردن', 'بایگانی'
REPORT = 'گزارش فروش'
MAIN = [[ADD, ITEMS], [ORDERS, REPORT]]
CANCEL = [[HOME]]
CATEGORIES = {title: key for key, title in Category.choices}
FIELDS = {'نام': 'name', 'قیمت': 'price', 'موجودی': 'stock', 'دسته': 'category', 'توضیحات': 'description', 'عکس': 'photo'}
QUESTIONS = {
    'name': 'نام محصول یا خدمت را بنویسید.', 'category': 'دسته را انتخاب کنید.',
    'price': 'قیمت واحد را به تومان وارد کنید (حداقل ۱۰۰۰).',
    'stock': 'تعداد کل موجودی یا ظرفیت پذیرش خدمت را بنویسید.',
    'description': 'مشخصات و توضیحات را بنویسید.', 'photo': 'یک عکس حداکثر ۵ مگابایتی بفرستید.',
}


def menu(s, text='مدیریت رکابیکس؛ یک گزینه را انتخاب کنید.'):
    s.clear()
    return text, MAIN


def ask(s, field):
    s['field'] = field
    rows = []
    if field == 'category':
        rows = [list(CATEGORIES)[:2], list(CATEGORIES)[2:]]
    elif field in ('description', 'photo') and s['mode'] == 'add':
        rows = [[SKIP]]
    return QUESTIONS[field], rows + CANCEL


def order_text(o):
    items = '\n'.join(str(line) for line in o.lines.all())
    prefix = 'آزمایشی | ' if o.sandbox else ''
    return (f'{prefix}سفارش #{o.pk} | {o.get_status_display()}\n{items}\n'
            f'{money(o.total)} تومان\n{o.name} | {o.phone}\n{o.address or "پذیرش در تعمیرگاه"}\n'
            f'{o.note}\nمرجع: {o.ref or "—"}\nرهگیری: {o.tracking or "—"}')


def report_text():
    o = reports.order_summary()
    lines = [f'سفارش‌های پرداخت‌شده ثبت‌شده امروز: {o["count"]}',
             f'جمع با ارسال: {money(o["sales"])} تومان',
             'فقط سفارش واقعی • به وقت تهران',
             f'در انتظار آماده‌سازی: {o["pending"]} | در حال آماده‌سازی: {o["packing"]}',
             f'نیازمند استرداد: {o["review"]} | خطای استعلام: {o["delayed"]}',
             'موجودی یا ظرفیت پایین (تا ۱۰ مورد):']
    low = list(reports.low_stock()[:10])
    lines.extend(f'#{p.pk} {p.name} | {p.free} آزاد' for p in low)
    if not low:
        lines.append('موردی نیست.')
    return '\n'.join(lines)


def describe(p):
    return (f'{p.name} | {p.get_category_display()}\nقیمت: {money(p.price)} تومان\n'
            f'موجودی: {p.stock} | رزرو: {p.reserved} | آزاد: {p.free}\n{p.description[:450]}')


def listing(s, kind, page=0):
    s.clear()
    if kind == ITEMS:
        qs = Product.objects.filter(archived=False).order_by('-pk')
    else:
        qs = Order.objects.exclude(status__in=[Status.EXPIRED, Status.WAIT])
    objects = list(qs[page * 8:page * 8 + 9])
    if not objects:
        return menu(s, 'موردی برای نمایش وجود ندارد.')
    s.update(mode='list', kind=kind, page=page)
    lines = []
    for item in objects[:8]:
        if kind == ITEMS:
            detail = f'{item.name[:60]} | {item.free} آزاد'
        else:
            prefix = 'آزمایشی | ' if item.sandbox else ''
            detail = f'{prefix}{item.get_status_display()} | {money(item.total)} تومان'
        lines.append(f'#{item.pk} — {detail}')
    nav = ([PREV] if page else []) + ([NEXT] if len(objects) > 8 else [])
    return '\n'.join(lines) + '\nشمارهٔ مورد را بفرستید.', ([nav] if nav else []) + CANCEL


def product_panel(s, p):
    s.clear()
    s.update(mode='product', pk=p.pk, stock_snapshot=p.stock)
    return f'#{p.pk} {describe(p)}', [['قیمت', 'موجودی', 'نام'], ['دسته', 'توضیحات', 'عکس'],
            ['مخفی کردن' if p.visible else 'نمایش', ARCHIVE], [ITEMS, HOME]]


def order_panel(s, o):
    s.clear()
    s.update(mode='order', pk=o.pk, expected=o.status)
    actions = {Status.PAID: 'شروع آماده‌سازی', Status.PACK: 'تحویل یا ارسال شد'}
    rows = [[actions[o.status]]] if o.status in actions else []
    if o.paid:
        rows.append(['ثبت رهگیری'])
    return order_text(o), rows + [[ORDERS, HOME]]


def parse(field, text, photo, adding):
    if field == 'photo':
        if adding and text == SKIP:
            return ''
        if not photo:
            raise ValidationError('عکس لازم است.')
        return photo
    if field == 'description' and adding and text == SKIP:
        return ''
    if field == 'category':
        text = CATEGORIES.get(text)
    if field in ('price', 'stock'):
        text = digits(text).replace('٬', '').replace(',', '')
        if not text.isdecimal() or len(text) > 12:
            raise ValidationError('عدد صحیح وارد کنید.')
    if not text:
        raise ValidationError('مقدار معتبر لازم است.')
    return Product._meta.get_field(field).clean(text, None)


def respond(s, text, photo=''):
    if text in (HOME, '/start', '/cancel', 'انصراف'):
        return menu(s)
    if text == REPORT:
        return menu(s, report_text())
    if text in (ITEMS, ORDERS):
        return listing(s, text)
    if text == ADD:
        s.clear()
        s.update(mode='add', draft={})
        return ask(s, 'name')
    mode = s.get('mode')
    if mode == 'list':
        if text in (NEXT, PREV):
            return listing(s, s['kind'], max(0, s['page'] + (1 if text == NEXT else -1)))
        key = digits(text.lstrip('#'))
        if not key.isdecimal() or len(key) > 15:
            return listing(s, s['kind'], s['page'])
        if s['kind'] == ITEMS:
            return product_panel(s, Product.objects.get(pk=key, archived=False))
        return order_panel(s, Order.objects.get(pk=key))
    if mode in ('add', 'edit'):
        field = s['field']
        try:
            value = parse(field, text, photo, mode == 'add')
        except ValidationError as e:
            prompt, rows = ask(s, field)
            return ' '.join(e.messages) + '\n' + prompt, rows
        if mode == 'add':
            draft = s['draft']
            draft[field] = value
            if field != 'photo':
                fields = list(QUESTIONS)
                return ask(s, fields[fields.index(field) + 1])
            s['mode'] = 'confirm'
            return 'پیش‌نمایش\n' + describe(Product(**draft)), [[CONFIRM], [HOME]]
        if field == 'photo':
            value = bale.photo(value)
        p = Product.objects.select_for_update().get(pk=s['pk'], archived=False)
        if field == 'stock' and s.get('stock_snapshot') != p.stock:
            panel, rows = product_panel(s, p)
            return 'موجودی تغییر کرده است. تعداد جدید را بررسی و دوباره ویرایش کنید.\n' + panel, rows
        if field == 'stock' and value < p.reserved:
            return f'حداقل موجودی با رزروهای فعلی {p.reserved} است. دوباره وارد کنید.', CANCEL
        setattr(p, field, value)
        p.save(update_fields=[field])
        return product_panel(s, p)
    if mode == 'confirm' and text == CONFIRM:
        draft = dict(s['draft'])
        file_id = draft.pop('photo')
        p = Product(**draft)
        if file_id:
            p.photo = bale.photo(file_id)
        p.full_clean()
        p.save()
        return menu(s, f'منتشر شد: #{p.pk} {p.name}')
    if mode in ('product', 'archive'):
        p = Product.objects.select_for_update().get(pk=s['pk'], archived=False)
        if mode == 'archive' and text == 'تأیید بایگانی':
            p.archived, p.visible = True, False
            p.save(update_fields=['archived', 'visible'])
            return menu(s, 'محصول از ویترین حذف شد. بازیابی از پنل وب ممکن است.')
        if text == ARCHIVE:
            s['mode'] = 'archive'
            return f'«{p.name}» بایگانی شود؟', [['تأیید بایگانی'], [BACK, HOME]]
        if text in FIELDS:
            s['mode'] = 'edit'
            return ask(s, FIELDS[text])
        if text in ('مخفی کردن', 'نمایش'):
            p.visible = text == 'نمایش'
            p.save(update_fields=['visible'])
        return product_panel(s, p)
    if mode in ('order', 'tracking'):
        o = Order.objects.select_for_update().get(pk=s['pk'])
        if mode == 'tracking' and o.paid:
            if not 1 <= len(text) <= 120:
                return 'رهگیری باید بین ۱ تا ۱۲۰ نویسه باشد.', CANCEL
            o.tracking = text
            o.save(update_fields=['tracking'])
        elif text == 'ثبت رهگیری' and o.paid:
            s['mode'] = 'tracking'
            return 'کد رهگیری را وارد کنید.', CANCEL
        elif (text, s['expected']) in [('شروع آماده‌سازی', Status.PAID), ('تحویل یا ارسال شد', Status.PACK)]:
            sales.advance(o.pk, s['expected'])
            o.refresh_from_db()
        return order_panel(s, o)
    return menu(s)


@transaction.atomic
def consume(update):
    cursor, _ = Cursor.objects.select_for_update().get_or_create(pk=1)
    if update['update_id'] < cursor.offset:
        return
    cursor.offset = update['update_id'] + 1
    cursor.save(update_fields=['offset'])
    msg = update.get('message') or {}
    uid = msg.get('from', {}).get('id')
    chat = msg.get('chat', {})
    if not isinstance(uid, int) or chat.get('type') != 'private' or chat.get('id') != uid:
        return
    content = (msg.get('text') or '').strip()
    if content == '/id':
        return uid, f'شناسه عددی شما: {uid}', []
    if uid not in settings.BALE_ADMIN_IDS:
        return
    state, _ = BotState.objects.get_or_create(user=uid)
    if timezone.now() - state.updated > timedelta(minutes=30):
        state.data = {}
    photos = msg.get('photo') or []
    file_id = photos[-1].get('file_id') if photos else ''
    try:
        text, rows = respond(state.data, content, file_id)
    except (Product.DoesNotExist, Order.DoesNotExist):
        text, rows = menu(state.data, 'موردی پیدا نشد.')
    except (ValidationError, bale.BaleError):
        text, rows = menu(state.data, 'ذخیره نشد؛ اطلاعات یا عکس را بررسی کنید.')
    state.save()
    return uid, text, rows
