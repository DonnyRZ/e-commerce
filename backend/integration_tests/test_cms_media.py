"""PostgreSQL contracts for media retention, draft restore and taxonomy visibility."""

import os
import unittest
from datetime import timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker

from cms import service as cms
from cms.media_usage import media_usage
from db.models import (
    Category, CmsContentEntry, CmsContentTranslation, CmsMediaAsset, CmsRevision, Order, OrderItem,
    Product, TelegramCartInquiry, User, utcnow,
)
from db.session import engine
from jobs import cleanup_orphan_media
from routers import cms_admin


@unittest.skipUnless(os.environ.get("APP_ENV") == "test", "isolated database only")
class CmsMediaTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # The API commits and the cleanup job creates its own session. Bind
        # both to savepoints so every change rolls back at the end of the test.
        self.addAsyncCleanup(engine.dispose)
        connection = await engine.connect()
        self.addAsyncCleanup(connection.close)
        outer = await connection.begin()
        self.addAsyncCleanup(outer.rollback)
        self.sessions = async_sessionmaker(
            connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
        self.user = User(id=uuid4().hex, role="admin")

    async def test_legacy_languages_are_hidden_on_edit_restore_and_publish(self):
        stamp = uuid4().hex
        snapshot = {
            "slug": stamp,
            "translations": {
                code: {"title": code, "body": "Text"} for code in ("id", "en", "ru", "uz")
            },
        }
        async with self.sessions() as session:
            entry = CmsContentEntry(
                content_type="page", status="published", slug=stamp,
                internal_name=stamp, draft_snapshot=snapshot,
            )
            session.add(entry)
            await session.flush()
            revision = CmsRevision(
                content_id=entry.id, content_type="page", action="published", version_number=1, snapshot=snapshot,
            )
            session.add(revision)
            for code, fields in snapshot["translations"].items():
                session.add(CmsContentTranslation(entry_id=entry.id, locale=code, **fields))
            await session.commit()
            args = {"user": self.user, "session": session}
            detail = await cms.entry_detail(session, entry)
            self.assertEqual(set(detail["translations"]), {"en", "id"})
            self.assertEqual(detail["completeness"], ["en", "id"])
            self.assertEqual(set(detail["working_copy"]["translations"]), {"en", "id"})
            saved = await cms_admin.update_content(
                entry.id, cms_admin.CmsContentPatchIn(expected_revision=1, internal_name="Edited"),
                publish_immediately=False, **args,
            )
            restored = await cms_admin.restore_revision(
                entry.id, revision.id, cms_admin.RevisionIn(expected_revision=saved["revision"]), **args,
            )
            published = await cms_admin.change_status(
                entry.id, cms_admin.StatusIn(action="publish", expected_revision=restored["revision"]), **args,
            )
            self.assertEqual(set(published["translations"]), {"id", "en"})
            self.assertIn("uz", revision.snapshot["translations"])
            with self.assertRaises(HTTPException) as rejected:
                await cms_admin.update_content(
                    entry.id, cms_admin.CmsContentPatchIn(
                        expected_revision=published["revision"], translations={"ru": {"title": "Old"}}
                    ), publish_immediately=False, **args,
                )
            self.assertEqual(rejected.exception.detail["error"], "invalid_locale")

    async def test_history_drafts_and_revisions_survive_both_delete_paths(self):
        stamp = uuid4().hex
        assets = [
            CmsMediaAsset(
                storage_key=f"{uuid4().hex}.png", checksum=uuid4().hex,
                created_at=utcnow() - timedelta(days=3700),
            )
            for _ in range(6)
        ]
        live, staged, old, ordered, requested, unused = assets
        async with self.sessions() as session:
            session.add_all(assets)
            await session.flush()
            entry = CmsContentEntry(
                content_type="page", status="published", slug=stamp, internal_name=stamp,
                media_id=live.id, draft_snapshot={"media_id": staged.id},
            )
            order = Order(order_number=stamp)
            session.add_all([entry, order])
            await session.flush()
            revision = CmsRevision(
                content_id=entry.id, content_type="page", action="published", version_number=1,
                snapshot={"slug": stamp, "media_id": old.id, "translations": {"en": {"title": "Old"}}},
            )
            session.add_all([
                revision,
                OrderItem(order_id=order.id, image_url=f"/api/v1/cms/media/file/{ordered.storage_key}?width=640"),
                TelegramCartInquiry(
                    reference=stamp, idempotency_key=stamp, cart_id=stamp,
                    snapshot={"items": [{"image_url": f"https://example.com/api/v1/cms/media/file/{requested.storage_key}"}]},
                ),
            ])
            await session.commit()
            refs = await media_usage(session, assets)
            for asset, kind in zip(assets, ["cms", "cms-draft", "cms-revision", "order", "inquiry"]):
                self.assertEqual([ref["type"] for ref in refs[asset.id]], [kind])
                with self.assertRaises(HTTPException) as blocked:
                    await cms_admin.delete_media(asset.id, user=self.user, session=session)
                self.assertEqual(blocked.exception.status_code, 409)
                self.assertEqual(blocked.exception.detail["error"], "media_in_use")

        storage = AsyncMock()
        with patch.object(cleanup_orphan_media, "SessionLocal", self.sessions), \
             patch.object(cleanup_orphan_media, "get_media_storage", return_value=storage):
            self.assertEqual(await cleanup_orphan_media.cleanup(older_than_days=3650, dry_run=True), 1)
            storage.delete.assert_not_awaited()
            self.assertEqual(await cleanup_orphan_media.cleanup(older_than_days=3650), 1)
            storage.delete.assert_awaited_once_with(unused.storage_key)

        async with self.sessions() as session:
            self.assertIsNone(await session.get(CmsMediaAsset, unused.id))
            restored = await cms_admin.restore_revision(
                entry.id, revision.id, cms_admin.RevisionIn(expected_revision=1),
                user=self.user, session=session,
            )
            self.assertEqual(restored["revision"], 2)
            self.assertEqual(restored["working_copy"]["media_id"], old.id)
            self.assertIn(old.storage_key, restored["working_copy"]["image_url"])

    async def test_picker_and_reference_validation_exclude_inactive_parent(self):
        stamp = uuid4().hex
        async with self.sessions() as session:
            user = User(email=f"{stamp}@example.com")
            root = Category(slug=stamp, department=stamp, kind="department", is_active=False)
            category = Category(slug=f"cat-{stamp}", department=stamp, parent=root, is_active=True)
            session.add_all([user, category])
            await session.flush()
            product = Product(slug=stamp, category_id=category.id, seller_id=user.id, status="active")
            session.add(product)
            await session.flush()
            args = (session, "hero", "test-hero", {"product_id": product.id}, None)
            picker = await cms_admin.list_cms_catalog_products(self.user, session, stamp, 10)
            self.assertFalse(picker["items"])
            with self.assertRaises(HTTPException) as blocked:
                await cms_admin._validate_references(*args)
            self.assertEqual(blocked.exception.detail["error"], "invalid_product_reference")
            root.is_active = True
            await session.flush()
            await cms_admin._validate_references(*args)
            picker = await cms_admin.list_cms_catalog_products(self.user, session, stamp, 10)
            self.assertEqual([item["id"] for item in picker["items"]], [product.id])
