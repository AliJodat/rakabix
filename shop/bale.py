"""Bale API adapter. Never log request URLs: they contain the bot token."""
from urllib.parse import quote
import requests
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from .images import MAX_BYTES, clean_photo


class BaleError(Exception):
    pass


def call(method, **payload):
    url = f'https://tapi.bale.ai/bot{settings.BALE_TOKEN}/{method}'
    try:
        response = requests.post(url, json=payload, timeout=(5, 25), allow_redirects=False)
        response.raise_for_status()
        data = response.json()
        if response.status_code == 200 and data.get('ok') is True and 'result' in data:
            return data['result']
    except (requests.RequestException, ValueError, AttributeError):
        pass
    raise BaleError('Bale request failed')


def send(chat_id, text, rows):
    buttons = [[{'text': name} for name in row] for row in rows]
    extra = {'reply_markup': {'keyboard': buttons}} if buttons else {}
    call('sendMessage', chat_id=chat_id, text=text[:3950], **extra)


def photo(file_id):
    result = call('getFile', file_id=file_id)
    path = result.get('file_path') if isinstance(result, dict) else None
    if not isinstance(path, str) or not path or '..' in path:
        raise BaleError
    url = f'https://tapi.bale.ai/file/bot{settings.BALE_TOKEN}/{quote(path.lstrip("/"))}'
    buf = bytearray()
    try:
        with requests.get(url, stream=True, timeout=(5, 12), allow_redirects=False) as r:
            r.raise_for_status()
            for chunk in r.iter_content(65536):
                buf.extend(chunk)
                if len(buf) > MAX_BYTES:
                    raise ValidationError('حجم عکس بیشتر از ۵ مگابایت است.')
    except requests.RequestException:
        raise BaleError from None
    return clean_photo(ContentFile(bytes(buf)))
