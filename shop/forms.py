import re
from django import forms
from django.core.exceptions import ValidationError
from .images import clean_photo
from .models import Product


def digits(value):
    return value.translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789'))


class Checkout(forms.Form):
    name = forms.CharField(label='نام و نام خانوادگی', min_length=3, max_length=100,
                           widget=forms.TextInput(attrs={'autocomplete': 'name'}))
    phone = forms.CharField(label='شماره موبایل', max_length=11,
                            widget=forms.TextInput(attrs={'placeholder': '09xxxxxxxxx', 'dir': 'ltr', 'inputmode': 'tel', 'autocomplete': 'tel'}))
    address = forms.CharField(label='شهر، نشانی کامل و کد پستی', min_length=10, max_length=600,
                              widget=forms.Textarea(attrs={'rows': 3, 'autocomplete': 'street-address'}))
    note = forms.CharField(label='توضیحات سفارش یا تعمیر (اختیاری)', required=False,
                           max_length=500, widget=forms.Textarea(attrs={'rows': 2}))

    def __init__(self, *args, deliver=True, **kwargs):
        super().__init__(*args, **kwargs)
        if not deliver:
            self.fields.pop('address')

    def clean_phone(self):
        value = digits(self.cleaned_data['phone'])
        if not re.fullmatch(r'09[0-9]{9}', value):
            raise ValidationError('شماره موبایل باید با ۰۹ شروع شود و ۱۱ رقم باشد.')
        return value


class ProductForm(forms.ModelForm):
    # A sale or a bot edit may have changed stock since the admin opened this form.
    stock_snapshot = forms.IntegerField(required=False, widget=forms.HiddenInput)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.initial['stock_snapshot'] = self.instance.stock

    class Meta:
        model = Product
        fields = '__all__'

    def clean_photo(self):
        photo = self.cleaned_data.get('photo')
        if photo and 'photo' in self.changed_data:
            return clean_photo(photo)
        return photo

    def clean(self):
        data = super().clean()
        if self.instance.pk:
            current = Product.objects.select_for_update().get(pk=self.instance.pk)
            if data.get('stock_snapshot') != current.stock:
                self.add_error('stock', 'موجودی از زمان باز شدن فرم تغییر کرده است. صفحه را دوباره بارگذاری کنید.')
            elif data.get('stock', 0) < current.reserved:
                self.add_error('stock', 'موجودی نباید از رزروهای فعال کمتر باشد.')
        return data
