from uuid import uuid4
from django.conf import settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from . import gateway, sales
from .forms import Checkout
from .models import Category, Product, Order, Status


def storefront(request):
    return {'categories': Category.choices, 'count': sum(request.session.get('cart', {}).values()),
            'last_ticket': request.session.get('last_ticket')}


@require_GET
def home(request):
    query = request.GET.get('q', '').strip()[:100]
    category = request.GET.get('c', '')
    products = Product.objects.filter(visible=True, archived=False)
    if category:
        if category not in Category.values:
            raise Http404
        products = products.filter(category=category)
    if query:
        products = products.filter(Q(name__icontains=query) | Q(description__icontains=query))
    sort = request.GET.get('sort', '')
    if sort in ('price', '-price', '-id'):
        products = products.order_by(sort, 'pk')
    page = Paginator(products, 12).get_page(request.GET.get('page'))
    return render(request, 'shop/index.html', {
        'page': page, 'query': query, 'category': category, 'sort': sort,
        'heading': dict(Category.choices).get(category, 'ویترین رکابیکس'),
        'hero': not (query or category or sort or page.number > 1),
    })


@require_GET
def detail(request, pk):
    p = get_object_or_404(Product, pk=pk, visible=True, archived=False)
    return render(request, 'shop/detail.html', {'p': p})


@require_POST
def change(request, pk):
    cart = request.session.get('cart', {})
    key = str(pk)
    action = request.POST.get('action')
    if action == 'remove':
        cart.pop(key, None)
    elif action in ('add', 'less'):
        p = get_object_or_404(Product, pk=pk, visible=True, archived=False)
        qty = cart.get(key, 0) + (1 if action == 'add' else -1)
        if qty <= 0:
            cart.pop(key, None)
        elif action == 'add' and qty > min(p.free, 20):
            messages.error(request, 'امکان افزودن تعداد بیشتری وجود ندارد.')
        else:
            cart[key] = qty
    request.session['cart'] = cart
    request.session.pop('checkout', None)
    return redirect('cart')


@never_cache
@require_GET
def cart(request):
    b = sales.basket(request.session.get('cart', {}))
    if b['missing']:
        request.session['cart'] = {str(r['p'].pk): r['qty'] for r in b['rows']}
        messages.warning(request, 'محصولی که از فروش خارج شده بود از سبد حذف شد.')
    return render(request, 'shop/cart.html', b)


@never_cache
@require_http_methods(['GET', 'POST'])
def checkout(request):
    cart = request.session.get('cart', {})
    b = sales.basket(cart)
    if not b['rows'] or b['missing']:
        return redirect('cart')
    ready = bool(settings.ZARINPAL_MERCHANT_ID)
    form = Checkout(request.POST if request.method == 'POST' else None, deliver=b['deliver'])
    if request.method == 'GET':
        request.session['checkout'] = {'ticket': str(uuid4()), 'quote': b['quote']}
    else:
        intent = request.session.get('checkout', {})
        if not intent or request.POST.get('ticket') != intent['ticket'] or intent['quote'] != b['quote']:
            messages.error(request, 'سبد یا قیمت تغییر کرده است. دوباره بررسی و تأیید کنید.')
            return redirect('cart')
        if ready and form.is_valid():
            try:
                order = sales.reserve(cart, intent['quote'], intent['ticket'], form.cleaned_data)
            except sales.BasketError as exc:
                messages.error(request, str(exc))
                return redirect('cart')
            except IntegrityError:
                messages.error(request, 'درخواست تکراری یا هم‌زمان بود. آخرین سفارش را بررسی کنید.')
                return redirect('cart')
            try:
                order.authority = gateway.request_payment(order)
                order.save(update_fields=['authority'])
            except (gateway.GatewayError, IntegrityError):
                sales.settle(order.pk)
                messages.error(request, 'اتصال به درگاه انجام نشد. رزرو آزاد شد؛ دوباره تلاش کنید.')
                return redirect('checkout')
            request.session.pop('checkout', None)
            request.session['last_ticket'] = str(order.ticket)
            request.session['cart'] = {}
            return redirect(gateway.start_url(order))
    return render(request, 'shop/checkout.html', {**b, 'form': form, 'ready': ready,
                  'sandbox': settings.ZARINPAL_SANDBOX, 'ticket': request.session['checkout']['ticket']})


@never_cache
@require_GET
def callback(request, ticket):
    order = get_object_or_404(Order, ticket=ticket)
    if not order.authority or order.authority != request.GET.get('Authority'):
        raise Http404
    if request.GET.get('Status', '').upper() == 'OK':
        try:
            sales.reconcile(order)
        except gateway.GatewayError:
            messages.warning(request, 'تأیید بانکی فعلاً ممکن نیست. در صورت کسر وجه دوباره پرداخت نکنید.')
    else:
        messages.info(request, 'پرداخت تکمیل نشد. تا پایان رزرو امکان ادامهٔ پرداخت دارید.')
    return redirect('receipt', ticket=ticket)


@never_cache
@require_http_methods(['GET', 'POST'])
def receipt(request, ticket):
    order = get_object_or_404(Order, ticket=ticket)
    if request.method == 'POST':
        try:
            sales.reconcile(order)
        except gateway.GatewayError:
            messages.warning(request, 'تأیید دریافت نشد. در صورت کسر وجه، با فروشگاه تماس بگیرید.')
        return redirect('receipt', ticket=ticket)
    retry = order.status == Status.WAIT and order.expires > timezone.now() and order.authority
    return render(request, 'shop/receipt.html', {'order': order, 'pay_url': gateway.start_url(order) if retry else ''})
