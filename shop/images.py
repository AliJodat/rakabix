from io import BytesIO
from uuid import uuid4
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from PIL import Image, ImageOps

MAX_BYTES = 5 * 1024 * 1024


def clean_photo(upload):
    if upload.size > MAX_BYTES:
        raise ValidationError('حجم عکس باید حداکثر ۵ مگابایت باشد.')
    try:
        upload.seek(0)
        with Image.open(upload, formats=('JPEG', 'PNG', 'WEBP')) as im:
            if im.width * im.height > 20_000_000:
                raise ValidationError('حداکثر اندازه تصویر ۲۰ مگاپیکسل است.')
            im.thumbnail((1400, 1400))
            image = ImageOps.exif_transpose(im).convert('RGBA' if im.has_transparency_data else 'RGB')
            buffer = BytesIO()
            image.save(buffer, 'WEBP', quality=86)
    except (Image.DecompressionBombError, ValueError, OSError, SyntaxError) as exc:
        raise ValidationError('یک تصویر سالم JPEG، PNG یا WebP بفرستید.') from exc
    return ContentFile(buffer.getvalue(), name=f'{uuid4().hex}.webp')
