"""Remove media assets that are no longer referenced by CMS content or products.

Run from the backend directory with a conservative retention window:

    python -m jobs.cleanup_orphan_media --older-than-days 7

Use ``--dry-run`` before enabling the scheduled job in production.
"""

import argparse
import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from cms.media_usage import media_usage
from db.models import CmsMediaAsset
from db.session import SessionLocal
from storage import get_media_storage

logger = logging.getLogger("jobs.cleanup_orphan_media")


async def cleanup(*, older_than_days: int = 7, dry_run: bool = False) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(days=older_than_days)
    storage = get_media_storage()
    async with SessionLocal() as session:
        candidates = select(CmsMediaAsset).where(
            CmsMediaAsset.is_archived.is_(False), CmsMediaAsset.created_at < cutoff
        ).order_by(CmsMediaAsset.id)
        if not dry_run:
            # Writers lock media rows before attaching them to content. Skip
            # busy candidates and check references after acquiring our locks.
            candidates = candidates.with_for_update(skip_locked=True)
        assets = (await session.scalars(candidates)).all()
        usages = await media_usage(session, assets)
        orphan_keys = []
        for asset in assets:
            if usages[asset.id]:
                continue
            logger.info("orphan media candidate id=%s key=%s", asset.id, asset.storage_key)
            orphan_keys.append(asset.storage_key)
            if not dry_run:
                await session.delete(asset)
        if dry_run:
            return len(orphan_keys)
        # Never delete backing files if the database transaction rolls back.
        await session.commit()
    for key in orphan_keys:
        try:
            await storage.delete(key)
        except Exception:
            logger.exception("storage cleanup pending for key=%s", key)
    return len(orphan_keys)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--older-than-days", type=int, default=7)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    count = asyncio.run(
        cleanup(older_than_days=max(args.older_than_days, 1), dry_run=args.dry_run)
    )
    logger.info("orphan media scan complete: %s candidate(s)", count)
