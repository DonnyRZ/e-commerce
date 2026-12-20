"""Fast checks for CMS write preconditions and media references."""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://unused:unused@127.0.0.1:1/cms-tests")
os.environ.setdefault("JWT_SECRET", "isolated-cms-tests-secret-never-used-for-auth")

from fastapi import HTTPException
from pydantic import ValidationError

from cms.media_usage import _references
from routers.cms_admin import CmsContentPatchIn, RevisionIn, StatusIn, _get_entry


class CmsSafetyTests(unittest.IsolatedAsyncioTestCase):
    def test_revision_is_required_for_content_updates_status_and_restore(self):
        for schema in (CmsContentPatchIn, RevisionIn, StatusIn):
            kwargs = {"action": "publish"} if schema is StatusIn else {}
            for bad in ({}, {"expected_revision": -1}, {"expected_revision": True}):
                with self.subTest(schema=schema, bad=bad), self.assertRaises(ValidationError):
                    schema(**kwargs, **bad)
            self.assertEqual(schema(**kwargs, expected_revision=0).expected_revision, 0)

    async def test_stale_edits_check_latest_version_after_obtaining_lock(self):
        session = AsyncMock()
        entry = SimpleNamespace(id="page")
        session.scalar.side_effect = [entry, 3]
        with self.assertRaises(HTTPException) as conflict:
            await _get_entry(session, entry.id, expected_revision=2)
        self.assertEqual(conflict.exception.status_code, 409)
        self.assertEqual(conflict.exception.detail, {"error": "cms_revision_conflict", "current_revision": 3})
        self.assertIn("FOR UPDATE", str(session.scalar.await_args_list[0].args[0]))
        session.scalar.side_effect = [entry, 0]
        self.assertIs(await _get_entry(session, entry.id, expected_revision=0), entry)

    def test_nested_history_and_legacy_gallery_urls(self):
        keys = {"a.png": "asset-a", "b.jpg": "asset-b"}
        references = [
            {"media_id": "asset-c"},
            {"payload": {"items": [{"image_url": "https://cdn.example/image/a.png?width=640"}]}},
            {"slides": [{"image_url": "/api/v1/cms/media/file/b.jpg#detail"}]},
            {"url": "/api/v1/cms/media/file/b.jpg?format=webp"},
            "/api/v1/cms/media/file/a.png",
            {"title": "https://example.com/b.jpg"},
            {"image_url": "/api/v1/cms/media/file/not-a.png"},
        ]
        self.assertCountEqual(
            _references(references, keys),
            ["asset-c", "asset-a", "asset-b", "asset-b", "asset-a"],
        )
