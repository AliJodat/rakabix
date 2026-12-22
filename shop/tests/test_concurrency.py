from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless
from uuid import uuid4

from django.db import connection, connections
from django.test import TransactionTestCase

from shop import sales
from shop.models import Category, Order, Product, Status


@skipUnless(connection.vendor == 'postgresql', 'Requires real PostgreSQL row locks')
class InventoryRaceTests(TransactionTestCase):
    def setUp(self):
        self.product = Product.objects.create(category=Category.GEAR, name='کلاه', price=200000, stock=1)
        self.cart = {str(self.product.pk): 1}
        self.quote = sales.basket(self.cart)['quote']

    def reserve(self):
        return sales.reserve(self.cart, self.quote, uuid4(), {'phone': '09123456789', 'name': 'نمونه', 'address': 'شهر نمونه'})

    def race(self, action):
        ready = Barrier(2, timeout=8)

        def run():
            try:
                ready.wait()
                return action()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(run) for _ in range(2)]
            return [f.result(timeout=12) for f in futures]

    def test_last_item_cannot_be_reserved_twice(self):
        def attempt():
            try:
                self.reserve()
                return True
            except sales.BasketError:
                return False
        self.assertCountEqual(self.race(attempt), [True, False])
        self.assertEqual(Order.objects.count(), 1)
        self.product.refresh_from_db()
        self.assertEqual(self.product.reserved, 1)

    def test_parallel_confirmations_decrement_stock_once(self):
        o = self.reserve()
        self.assertEqual(self.race(lambda: sales.settle(o.pk, '42').status), [Status.PAID, Status.PAID])
        self.product.refresh_from_db()
        self.assertEqual((self.product.stock, self.product.reserved), (0, 0))
