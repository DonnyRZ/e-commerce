"""Exercise both inquiry sources against the isolated CI database."""

from datetime import timedelta
import secrets
from unittest import IsolatedAsyncioTestCase

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import APP_ENV
from db.models import (
    Category, Product, ProductVariant, TelegramBusinessConnection, TelegramCartInquiry,
    TelegramConversation, TelegramProductCandidate, User, utcnow,
)
from db.session import engine
from routers import admin, cms_admin, manual_orders, telegram_inbox
from telegram_inquiries import make_snapshot


class PendingOrders(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertEqual(APP_ENV, "test")
        conn = await engine.connect()
        tx = await conn.begin()
        self.s = AsyncSession(bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint")
        self.addAsyncCleanup(engine.dispose)
        self.addAsyncCleanup(conn.close)
        self.addAsyncCleanup(tx.rollback)
        self.addAsyncCleanup(self.s.close)
        self.user = await self.s.scalar(select(User).where(User.role == "admin"))
        key = secrets.token_hex(8)
        self.root = Category(slug=key, kind="department", department=key)
        self.cat = Category(slug=key+"-cat", department=key, parent=self.root)
        self.s.add(self.cat)
        await self.s.flush()
        self.product = Product(category_id=self.cat.id, seller_id=self.user.id, slug=key+"-product",
                               base_price=15200, status="active")
        self.variant = ProductVariant(product=self.product, sku=key, option_values={"size": "L"})
        self.s.add_all([self.variant, TelegramBusinessConnection(
            connection_id=key, business_user_id="98765", username="test", is_enabled=True,
        )])
        await self.s.flush()
        self.chat = TelegramConversation(connection_id=key, chat_id=888888, locale="id")
        self.s.add(self.chat)
        await self.s.flush()
        self.sku = key
        self.args = dict(user=self.user, session=self.s)

    async def order(self, ref, prices=None):
        payload = manual_orders.ManualOrderCreateIn(
            confirmed_prices=prices, shipping_address={"recipient_name": "Test", "phone": "123"},
            shipping_amount=4500,
        )
        return await manual_orders.create_manual_order(ref, payload, idempotency_key=None, **self.args)

    async def test_merged_confirmations_price_conflicts_and_retry(self):
        candidates = [TelegramProductCandidate(
            conversation_id=self.chat.id, product_id=self.product.id, variant_id=self.variant.id,
            sku=self.sku, product_name=self.product.slug, quantity=n, status="confirmed",
            option_values={"size": "L"}, callback_token=secrets.token_hex(10),
        ) for n in (1, 2)]
        self.s.add_all(candidates)
        await self.s.flush()
        request = telegram_inbox.InboxPendingOrderCreateIn(candidate_ids=[c.id for c in candidates])
        result = await telegram_inbox.add_conversation_candidates_to_pending_orders(
            self.chat.id, request, idempotency_key=secrets.token_hex(12), **self.args
        )
        ref = result["reference"]
        detail = await manual_orders.get_telegram_inquiry(ref, **self.args)
        self.assertEqual((detail["item_count"], detail["unit_count"], detail["subtotal"]), (1, 3, 45600))
        self.assertEqual((await admin._pending_references(self.s, product_id=self.product.id))["telegram_candidates"], 2)
        # Older Inbox versions stored separate rows for the same SKU.
        inquiry = await self.s.scalar(select(TelegramCartInquiry).where(TelegramCartInquiry.reference == ref))
        original = inquiry.snapshot["items"][0]
        self.assertEqual(original["quantity"], 3)
        legacy_rows = []
        for candidate in candidates:
            row = dict(original, quantity=candidate.quantity, line_total=15200*candidate.quantity,
                       _candidate_id=candidate.id)
            row.pop("_candidate_ids")
            legacy_rows.append(row)
        inquiry.snapshot = dict(inquiry.snapshot, items=legacy_rows)
        await self.s.flush()
        detail = await manual_orders.get_telegram_inquiry(ref, **self.args)
        self.assertEqual((detail["item_count"], detail["unit_count"]), (1, 3))
        prices = None
        for price in (53000, 55000):
            self.variant.price_override = price
            await self.s.flush()
            with self.assertRaises(HTTPException) as error:
                await self.order(ref, prices)
            self.assertEqual(error.exception.detail["error"], "inquiry_price_changed")
            prices = error.exception.detail["prices"]
            self.assertEqual(prices, {self.sku: price})
            self.assertTrue(all(c.order_id is None for c in candidates))
        result = await self.order(ref, prices)
        self.assertEqual(result["grand_total"], 169500)
        self.assertEqual(result["items"][0]["quantity"], 3)
        self.assertEqual(result["items"][0]["option_values"], {"size": "L"})
        self.assertTrue(all(c.status == "ordered" for c in candidates))
        self.assertEqual((await self.order(ref))["order_number"], result["order_number"])

    async def test_web_reused_sku_and_changed_options(self):
        snapshot = make_snapshot({"items": [{
            "product_id": self.product.id, "variant_id": self.variant.id, "sku": self.sku,
            "option_values": {"size": "L"}, "quantity": 2, "unit_price": 15200, "line_total": 30400,
        }], "subtotal": 30400}, "id")
        inquiry = TelegramCartInquiry(
            reference="SC-"+secrets.token_hex(16), source="web", status="sent", snapshot=snapshot,
            expires_at=utcnow()+timedelta(days=1), telegram_chat_id=self.chat.chat_id,
            telegram_connection_id=self.chat.connection_id, idempotency_key=secrets.token_hex(16),
        )
        self.s.add(inquiry)
        await self.s.flush()
        self.assertEqual((await admin._pending_references(self.s, variant_id=self.variant.id))["web_inquiries"], 1)
        self.product.status = "inactive"
        await self.s.flush()
        with self.assertRaises(HTTPException) as blocked:
            await admin.admin_delete_product(self.product.id, expected_revision=self.product.revision, **self.args)
        self.assertEqual(blocked.exception.detail["error"], "product_in_use")
        self.product.status = "active"
        self.variant.option_values = {"size": "XXL"}
        await self.s.flush()
        with self.assertRaises(HTTPException) as error:
            await self.order(inquiry.reference)
        self.assertEqual(error.exception.detail["error"], "inquiry_item_changed")
        self.variant.sku += "-retired"
        await self.s.flush()
        self.s.add(ProductVariant(product=self.product, sku=self.sku, option_values={"size": "L"}))
        await self.s.flush()
        with self.assertRaises(HTTPException) as error:
            await self.order(inquiry.reference)
        self.assertEqual(error.exception.detail["error"], "inquiry_item_changed")
        self.assertIsNone(inquiry.order_id)

    async def test_hidden_category_or_department_excluded_in_both_pickers(self):
        for hidden in (None, self.cat, self.root):
            self.cat.is_active = hidden is not self.cat
            self.root.is_active = hidden is not self.root
            await self.s.flush()
            cms = await cms_admin.list_cms_catalog_products(q=self.sku, page_size=10, **self.args)
            inbox = await telegram_inbox.search_products(q=self.sku, locale="id", **self.args)
            for result in (cms, inbox):
                self.assertEqual(len(result["items"]), 1 if hidden is None else 0)
