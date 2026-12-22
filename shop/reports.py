from django.db.models import Count, F, Q, Sum
from django.utils import timezone
from .models import Order, Product, Status


def order_summary():
    """Totals are by order creation date in the store's local time, including shipping."""
    midnight = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    paid_today = Q(created__gte=midnight, status__in=[Status.PAID, Status.PACK, Status.DONE])
    return Order.objects.filter(sandbox=False).aggregate(
        sales=Sum('total', filter=paid_today, default=0),
        count=Count('id', filter=paid_today),
        pending=Count('id', filter=Q(status=Status.PAID)),
        packing=Count('id', filter=Q(status=Status.PACK)),
        review=Count('id', filter=Q(status=Status.REVIEW)),
        delayed=Count('id', filter=Q(status=Status.WAIT, verify_after__isnull=False)),
    )


def low_stock():
    return (Product.objects.filter(visible=True, archived=False, stock__lte=F('reserved') + 2)
            .order_by(F('stock') - F('reserved'), 'pk'))
