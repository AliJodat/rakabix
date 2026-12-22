from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import path
from shop import views

urlpatterns = [
    path('', views.home, name='home'),
    path('product/<int:pk>/', views.detail, name='detail'),
    path('cart/', views.cart, name='cart'),
    path('cart/<int:pk>/', views.change, name='change'),
    path('checkout/', views.checkout, name='checkout'),
    path('payment/callback/<uuid:ticket>/', views.callback, name='callback'),
    path('order/<uuid:ticket>/', views.receipt, name='receipt'),
    path('admin/', admin.site.urls),
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
