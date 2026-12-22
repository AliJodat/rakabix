from django import template
from shop import reports

register = template.Library()


@register.simple_tag
def dashboard(user):
    data = {}
    if user.has_perm('shop.view_order') or user.has_perm('shop.change_order'):
        data['orders'] = reports.order_summary()
    if user.has_perm('shop.view_product') or user.has_perm('shop.change_product'):
        data['low'] = reports.low_stock()[:6]
    return data


@register.filter
def fa(value):
    return str(value).translate(str.maketrans('0123456789,', '۰۱۲۳۴۵۶۷۸۹٬'))


@register.filter
def money(value):
    return fa(f'{int(value):,}')
