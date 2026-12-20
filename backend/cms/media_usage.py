"""Shared dependency checks for the CMS library and orphan cleanup."""

from urllib.parse import unquote, urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import (
    Category, CmsContentEntry, CmsMediaAsset, CmsRevision, Order, OrderItem,
    Product, ProductVariant, TelegramCartInquiry, TelegramInboxMessage,
    TelegramProductCandidate,
)


def _references(value, storage_keys: dict[str, str]):
    """Read legacy strings and nested media descriptors, including historical URLs."""
    if isinstance(value, dict):
        media_id = value.get("media_id")
        if isinstance(media_id, str):
            yield media_id
        for key, item in value.items():
            if key in ("url", "image_url") or isinstance(item, (dict, list)):
                yield from _references(item, storage_keys)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _references(item, storage_keys)
    elif isinstance(value, str) and "/" in value:
        # Local paths, fully qualified URLs and CDN/S3 URLs share the same
        # unique storage key. Query parameters such as ?width=640 are immaterial.
        try:
            path = urlsplit(value).path
        except ValueError:
            return
        media_id = storage_keys.get(unquote(path.rstrip("/").rsplit("/", 1)[-1]))
        if media_id:
            yield media_id


async def media_usage(session: AsyncSession, assets: list[CmsMediaAsset]) -> dict[str, list[dict]]:
    """Index references once per page/batch without loading whole model graphs.

    Deletion callers lock candidate media rows first. Revisions are retained
    only while their parent exists, including archived content that can return.
    """
    usages = {asset.id: [] for asset in assets}
    if not usages:
        return usages
    storage_keys = {asset.storage_key: asset.id for asset in assets}

    def record(value, kind, row_id, label, href):
        for media_id in set(_references(value, storage_keys)):
            if media_id in usages:
                usages[media_id].append({"type": kind, "id": row_id, "label": label, "href": href})

    async def rows(stmt):
        result = await session.stream(stmt.execution_options(yield_per=250))
        async for row in result:
            yield row

    async for row in rows(select(
        CmsContentEntry.id, CmsContentEntry.internal_name, CmsContentEntry.slug,
        CmsContentEntry.media_id, CmsContentEntry.payload, CmsContentEntry.draft_snapshot,
    )):
        target = (row.id, row.internal_name or row.slug, f"/admin/cms/{row.id}")
        record({"media_id": row.media_id, "payload": row.payload}, "cms", *target)
        record(row.draft_snapshot, "cms-draft", *target)

    async for row in rows(select(
        CmsRevision.id, CmsRevision.content_id, CmsRevision.version_number,
        CmsRevision.snapshot, CmsContentEntry.internal_name,
    ).join(CmsContentEntry, CmsRevision.content_id == CmsContentEntry.id)):
        record(row.snapshot, "cms-revision", row.id,
               f"{row.internal_name} · v{row.version_number}", f"/admin/cms/{row.content_id}")

    async for row in rows(select(
        Category.id, Category.kind, Category.slug, Category.media_id, Category.image_url,
    )):
        record(dict(row._mapping), row.kind, row.id, row.slug, "/admin/categories")

    async for row in rows(select(
        ProductVariant.id, ProductVariant.sku, ProductVariant.media_id,
        ProductVariant.image_url, ProductVariant.product_id, Product.slug,
    ).join(Product, ProductVariant.product_id == Product.id)):
        record(dict(row._mapping), "variant", row.id, f"{row.slug} · {row.sku}",
               f"/admin/products/{row.product_id}")

    async for row in rows(select(Product.id, Product.slug, Product.media)):
        record(row.media, "product", row.id, row.slug, f"/admin/products/{row.id}")

    async for row in rows(select(
        OrderItem.id, OrderItem.image_url, Order.order_number,
    ).join(Order, OrderItem.order_id == Order.id).where(OrderItem.image_url.is_not(None))):
        record(row.image_url, "order", row.id, row.order_number, f"/admin/orders/{row.order_number}")

    async for row in rows(select(
        TelegramCartInquiry.id, TelegramCartInquiry.reference, TelegramCartInquiry.snapshot,
    ).where(TelegramCartInquiry.snapshot.is_not(None))):
        record(row.snapshot, "inquiry", row.id, row.reference, f"/admin/orders/inquiry/{row.reference}")

    async for row in rows(select(
        TelegramProductCandidate.id, TelegramProductCandidate.sku, TelegramProductCandidate.image_url,
    ).where(TelegramProductCandidate.image_url.is_not(None))):
        record(row.image_url, "telegram-candidate", row.id, row.sku, "/admin/telegram-inbox")

    async for row in rows(select(
        TelegramInboxMessage.id, TelegramInboxMessage.rich_content,
    ).where(TelegramInboxMessage.rich_content.is_not(None))):
        record(row.rich_content, "telegram-message", row.id, "Telegram", "/admin/telegram-inbox")
    return usages
