"""Validate immutable inquiry details before creating a payable order."""

from fastapi import HTTPException


def conflict(code, **extra):
    return HTTPException(status_code=409, detail={"error": code, **extra})


def catalog_price(product, variant):
    if variant.sale_price_override is not None:
        return int(variant.sale_price_override)
    if variant.price_override is not None:
        return int(variant.price_override)
    return int(product.base_price)


def merge_items(items):
    """Consolidate equivalent lines, retaining every underlying confirmation."""
    merged = {}
    for raw in items:
        sku = raw.get("sku")
        quantity = raw.get("quantity")
        if not sku or type(quantity) is not int or quantity < 1:
            raise conflict("inquiry_item_invalid")
        ids = raw.get("_candidate_ids") or (
            [raw["_candidate_id"]] if raw.get("_candidate_id") else []
        )
        if sku not in merged:
            merged[sku] = dict(raw)
            if ids:
                merged[sku]["_candidate_ids"] = list(ids)
            continue
        entry = merged[sku]
        for key in ("_cart_product_id", "_cart_variant_id", "option_values", "variant", "unit_price"):
            if entry.get(key) != raw.get(key):
                raise conflict("inquiry_item_changed", sku=sku)
        entry["quantity"] += quantity
        if entry["quantity"] > 99:
            raise conflict("inquiry_quantity_limit", sku=sku)
        entry["line_total"] = entry["quantity"] * entry["unit_price"]
        if ids:
            entry.setdefault("_candidate_ids", []).extend(ids)
    return list(merged.values())


def validate_identity(raw, variant, candidates):
    """Never infer identity from a reusable SKU, even for legacy requests."""
    options = raw.get("option_values")
    if candidates is not None:
        ids = raw.get("_candidate_ids") or []
        rows = [candidates.get(key) for key in ids]
        if not rows or any(row is None for row in rows):
            raise conflict("pending_order_candidate_unavailable")
        if options is None:
            options = rows[0].option_values or {}
        matches = sum(row.quantity for row in rows) == raw["quantity"] and all(
            row.product_id == variant.product_id and row.variant_id == variant.id
            and row.sku == variant.sku and (row.option_values or {}) == options
            for row in rows
        )
    else:
        matches = (
            raw.get("_cart_product_id") == variant.product_id
            and raw.get("_cart_variant_id") == variant.id
        )
    if not matches or raw["sku"] != variant.sku or options != (variant.option_values or {}):
        raise conflict("inquiry_item_changed", sku=raw["sku"])
    return options


def verify_prices(items, prices, confirmed):
    quoted = {item["sku"]: item.get("unit_price") for item in items}
    if prices != (quoted if confirmed is None else confirmed):
        raise conflict("inquiry_price_changed", prices=prices)
