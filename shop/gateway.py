import re
import requests
from django.conf import settings
from django.urls import reverse


class GatewayError(Exception):
    pass


def api(order, method, **fields):
    host = 'sandbox.zarinpal.com' if order.sandbox else 'payment.zarinpal.com'
    payload = {'merchant_id': settings.ZARINPAL_MERCHANT_ID, 'amount': order.total * 10, **fields}
    if not payload['merchant_id']:
        raise GatewayError
    try:
        r = requests.post(f'https://{host}/pg/v4/payment/{method}.json', json=payload,
                          timeout=(4, 10), allow_redirects=False)
        result = r.json()
        errors = result.get('errors')
        if (method == 'verify' and r.status_code in (200, 400, 422)
                and isinstance(errors, dict) and errors.get('code') == -51):
            return {'code': -51}
        data = result.get('data')
        if r.status_code == 200 and isinstance(data, dict):
            return data
    except (requests.RequestException, ValueError, AttributeError) as exc:
        raise GatewayError from exc
    raise GatewayError


def request_payment(order):
    callback = settings.SITE_URL + reverse('callback', args=[order.ticket])
    data = api(order, 'request', description=f'Rekabix #{order.pk}', callback_url=callback, currency='IRR')
    authority = data.get('authority')
    if data.get('code') != 100 or not isinstance(authority, str) or not re.fullmatch('[A-Za-z0-9]{10,80}', authority):
        raise GatewayError
    return authority


def start_url(order):
    host = 'sandbox.zarinpal.com' if order.sandbox else 'payment.zarinpal.com'
    return f'https://{host}/pg/StartPay/{order.authority}'


def verify(order):
    data = api(order, 'verify', authority=order.authority)
    if data.get('code') == -51:
        return None
    ref = data.get('ref_id')
    if data.get('code') not in (100, 101) or not re.fullmatch(r'[1-9][0-9]{0,79}', str(ref)):
        raise GatewayError
    return str(ref)
