from datetime import timedelta
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from . import gateway
from .models import Line, Order, Product, Status


class BasketError(Exception):
    pass


def basket(cart, lock=False):
    products = Product.objects.filter(pk__in=cart, visible=True, archived=False).order_by('pk')
    if lock:
        products = products.select_for_update()
    rows, subtotal, deliver = [], 0, False
    for p in products:
        qty = cart[str(p.pk)]
        amount = p.price * qty
        rows.append({'p': p, 'qty': qty, 'amount': amount})
        subtotal += amount
        deliver |= not p.service
    shipping = settings.SHIPPING_TOMAN if deliver else 0
    return {'rows': rows, 'subtotal': subtotal, 'shipping': shipping, 'deliver': deliver,
            'total': subtotal + shipping, 'missing': len(cart) != len(rows),
            'quote': [[r['p'].pk, r['qty'], r['p'].price, r['p'].category, r['p'].name] for r in rows] + [shipping]}


@transaction.atomic
def reserve(cart, quote, ticket, customer):
    b = basket(cart, lock=True)
    if not b['rows'] or b['missing'] or b['quote'] != quote:
        raise BasketError('قیمت یا سبد تغییر کرده است. لطفاً دوباره بررسی کنید.')
    if b['deliver'] and not customer.get('address'):
        raise BasketError('نشانی تحویل الزامی است.')
    if Order.objects.filter(phone=customer['phone'], status=Status.WAIT).count() >= 3:
        raise BasketError('ابتدا پرداخت‌های قبلی را تکمیل کنید یا تا پایان رزرو صبر کنید.')
    order = Order.objects.create(ticket=ticket, expires=timezone.now() + timedelta(minutes=30),
                                 sandbox=settings.ZARINPAL_SANDBOX, total=b['total'], shipping=b['shipping'], **customer)
    for row in b['rows']:
        p, qty = row['p'], row['qty']
        if not 1 <= qty <= min(p.free, 20):
            raise BasketError(f'موجودی «{p.name}» کافی نیست.')
        p.reserved += qty
        p.save(update_fields=['reserved'])
        Line.objects.create(order=order, product=p, price=p.price, name=p.name, qty=qty)
    return order


@transaction.atomic
def settle(pk, ref=None):
    """Serialize callback, admin reconciliation and expiry. Never sell a released hold twice."""
    order = Order.objects.select_for_update().get(pk=pk)
    if order.status == Status.WAIT:
        for line in order.lines.order_by('product_id'):
            product = Product.objects.select_for_update().get(pk=line.product_id)
            product.reserved -= line.qty
            if ref:
                product.stock -= line.qty
            product.save(update_fields=['stock', 'reserved'])
        order.status = Status.PAID if ref else Status.EXPIRED
    elif order.status == Status.EXPIRED and ref:
        order.status = Status.REVIEW
    else:
        return order
    order.ref = ref or ''
    order.verify_after = None
    order.save(update_fields=['status', 'ref', 'verify_after'])
    return order


def reconcile(order):
    if not order.authority or order.status not in (Status.WAIT, Status.EXPIRED):
        return order
    ref = gateway.verify(order)
    if ref or order.expires <= timezone.now():
        return settle(order.pk, ref)
    return order


def expire_holds():
    now = timezone.now()
    expired = Order.objects.filter(Q(verify_after__isnull=True) | Q(verify_after__lte=now),
                                   status=Status.WAIT, expires__lte=now).order_by('expires')
    for order in expired[:30]:
        if order.authority:
            try:
                reconcile(order)
            except gateway.GatewayError:
                # Keep the stock on hold but never reopen the payment link during outages.
                Order.objects.filter(pk=order.pk, status=Status.WAIT).update(
                    verify_after=timezone.now() + timedelta(minutes=5))
        else:
            settle(order.pk)


@transaction.atomic
def advance(pk, expected):
    order = Order.objects.select_for_update().get(pk=pk)
    next_state = {Status.PAID: Status.PACK, Status.PACK: Status.DONE, Status.REVIEW: Status.REFUNDED}
    if order.status != expected or expected not in next_state:
        return False
    order.status = next_state[expected]
    order.save(update_fields=['status'])
    return True
