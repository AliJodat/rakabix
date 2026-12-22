from django.contrib import admin, messages
from . import sales, gateway
from .forms import ProductForm
from .models import Product, Order, Line, Status

admin.site.site_header = 'مدیریت رکابیکس'
admin.site.site_title = 'Rekabix'
admin.site.index_title = 'پیشخوان فروشگاه'
admin.site.index_template = 'shop/admin_index.html'


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    form = ProductForm
    list_display = ['id', 'name', 'category', 'price', 'stock', 'reserved', 'available', 'visible', 'archived']

    @admin.display(description='قابل فروش')
    def available(self, obj):
        return obj.free

    list_filter = ['category', 'visible', 'archived', 'featured']
    search_fields = ['name']
    readonly_fields = ['reserved']
    actions = ['hide', 'archive']

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        if change:
            obj.save(update_fields=form.changed_data)
        else:
            obj.save()

    @admin.action(permissions=['change'], description='مخفی کردن از سایت')
    def hide(self, request, queryset):
        queryset.update(visible=False)

    @admin.action(permissions=['change'], description='انتقال به بایگانی')
    def archive(self, request, queryset):
        queryset.update(archived=True, visible=False)


class Items(admin.TabularInline):
    model = Line
    extra = 0
    readonly_fields = ['product', 'name', 'qty', 'price']
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ['id', 'name', 'phone', 'total', 'status', 'sandbox', 'created']
    list_filter = ['status', 'sandbox', 'created', ('verify_after', admin.EmptyFieldListFilter)]
    search_fields = ['=id', 'phone', 'name', 'ref']
    readonly_fields = [f.name for f in Order._meta.fields if f.name not in ('tracking', 'notified')]
    exclude = ['notified']
    actions = ['prepare', 'finish', 'verify', 'refund_record']
    inlines = [Items]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        obj.save(update_fields=['tracking'])

    def transition(self, request, queryset, expected):
        count = sum(sales.advance(pk, expected) for pk in queryset.values_list('pk', flat=True))
        self.message_user(request, f'{count} سفارش تغییر وضعیت داد.')

    @admin.action(permissions=['change'], description='سفارش پرداخت‌شده ← آماده‌سازی')
    def prepare(self, request, queryset):
        self.transition(request, queryset, Status.PAID)

    @admin.action(permissions=['change'], description='سفارش در آماده‌سازی ← ارسال یا انجام شد')
    def finish(self, request, queryset):
        self.transition(request, queryset, Status.PACK)

    @admin.action(permissions=['change'], description='ثبت استرداد پرداخت دیرهنگام (فقط پس از برگشت واقعی وجه خارج از سایت)')
    def refund_record(self, request, queryset):
        self.transition(request, queryset, Status.REVIEW)

    @admin.action(permissions=['change'], description='استعلام مجدد پرداخت از زرین‌پال (حداکثر ۵ مورد)')
    def verify(self, request, queryset):
        for order in queryset[:5]:
            try:
                sales.reconcile(order)
            except gateway.GatewayError:
                self.message_user(request, f'خطا در استعلام سفارش {order.pk}', messages.WARNING)
