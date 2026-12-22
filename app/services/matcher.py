"""Receipt and promotion matching engine for 30-day price adjustments."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
import re
import sqlite3
from datetime import date
from typing import Any

from app.services.coupon_ocr import STOPWORDS


def _to_dec(val: Any) -> Decimal:
    return Decimal(str(val or 0))


def _round_cents(val: Decimal) -> float:
    return float(val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


# Keep category words available to corroborate short names, but never let
# them identify a product on their own. Apply this to cached titles too.
_NON_IDENTIFYING_WORDS = STOPWORDS | {
    "any", "set", "cost", "off", "per", "buy", "get", "the", "and", "for",
    "greek", "yogurt", "lowfat", "nonfat", "diapers", "laundry", "detergent",
    "pods", "beads", "scent", "booster", "jogger", "tires",
}


def _receipt_brand_tokens(item: sqlite3.Row | dict[str, Any]) -> set[str]:
    blob = f"{item['clean_name'] or ''} {item['raw_description'] or ''}".lower()
    raw_tokens = re.findall(r"\b[a-z]{3,}\b", blob)
    return {t for t in raw_tokens if t not in STOPWORDS}


def _keyword_matches(item_number: str, item_tokens: set[str], obs: sqlite3.Row) -> bool:
    title = obs["item_name"] or ""
    keywords = set((obs["match_keywords"] or "").lower().split(","))
    if not item_tokens.intersection(keywords):
        return False

    # OCR can leave a SKU inside the title without its "Item" label. Use it
    # as a constraint, never as proof of an exact match.
    numbers = re.findall(r"\b\d{6,7}\b", title)
    if numbers:
        return item_number in numbers

    # Stored keywords are sorted and omit short brands. Read the original
    # title in order, skipping generic words and promotional lead-ins.
    for word in re.findall(r"\b[a-z]{3,}\b", title.lower()):
        if word in _NON_IDENTIFYING_WORDS:
            continue
        # A short word (e.g. Lee) must also have the keyword overlap above.
        return word in item_tokens and (len(word) < 5 or word in keywords)
    return False


def compute_savings(
    item: sqlite3.Row | dict[str, Any],
    obs: sqlite3.Row | dict[str, Any],
) -> tuple[float, float, float | None]:
    """Return (savings_per_unit, total_savings, estimated_sale_price) using Decimal math.

    Honors promo `quantity_limit` (e.g., LIMIT 3 PER SIZE) so multi-unit buys don't
    over-estimate refundable savings.
    """
    unit_paid = _to_dec(item["unit_price_paid"])
    inst_applied = _to_dec(item["instant_savings_applied"])
    net_unit_paid = _to_dec(item["net_unit_price"])
    qty = _to_dec(item["qty"])

    if obs["promo_type"] == "fixed_price":
        promo_price = _to_dec(obs["promo_price"])
        savings_per_unit = net_unit_paid - promo_price
        est_sale_price = _round_cents(promo_price)
    else:
        # amount_off: e.g. "$10.00 off" in Monthly Coupon Book
        discount_amount = _to_dec(obs["discount_amount"])
        savings_per_unit = discount_amount - inst_applied
        est_sale_price = _round_cents(max(Decimal("0"), unit_paid - discount_amount))

    if savings_per_unit <= 0:
        return 0.0, 0.0, est_sale_price

    # Clamp qualifying units to promo quantity_limit when present
    qty_limit = obs["quantity_limit"] if "quantity_limit" in obs.keys() else None
    qualified_qty = min(qty, _to_dec(qty_limit)) if qty_limit else qty

    return _round_cents(savings_per_unit), _round_cents(savings_per_unit * qualified_qty), est_sale_price


def recompute_adjustments(
    conn: sqlite3.Connection,
    today: date,
    min_savings_amount: float,
    now_iso: str,
) -> dict[str, int]:
    """Match all receipt items against price observations and refresh statuses.

    Preserves user-resolved statuses ('adjusted' and 'dismissed').
    """
    today_str = today.isoformat()

    items = conn.execute(
        """
        SELECT ri.*, r.purchase_date, r.channel, w.code AS warehouse_code
        FROM receipt_items ri
        JOIN receipts r ON r.id = ri.receipt_id
        LEFT JOIN warehouses w ON w.id = r.warehouse_id
        """
    ).fetchall()

    observations = conn.execute("SELECT * FROM price_observations").fetchall()
    obs_by_item: dict[str, list[sqlite3.Row]] = {}
    obs_by_prefix5: dict[str, list[sqlite3.Row]] = {}
    keyword_obs: list[sqlite3.Row] = []
    for obs in observations:
        mode = obs["match_mode"] if "match_mode" in obs.keys() else "exact"
        if mode == "keyword":
            keyword_obs.append(obs)
        else:
            num = obs["item_number"]
            obs_by_item.setdefault(num, []).append(obs)
            if len(num) >= 5:
                obs_by_prefix5.setdefault(num[:5], []).append(obs)

    created = 0
    updated = 0
    expired_count = 0

    # Retire old suggestions when a stricter rule or better match replaces them.
    stale = {
        (row["receipt_item_id"], row["observation_id"]): row["id"]
        for row in conn.execute(
            """SELECT id, receipt_item_id, observation_id FROM adjustments
               WHERE match_type = 'keyword' AND status IN ('eligible', 'upcoming')"""
        )
    }
    for item in items:
        purchase_dt = date.fromisoformat(item["purchase_date"])
        expires_dt = date.fromisoformat(item["expires_on"])
        exact_candidates = [(obs, "exact") for obs in obs_by_item.get(item["item_number"], [])]
        candidates: list[tuple[sqlite3.Row, str]] = list(exact_candidates)

        # Fallback 1: 5-digit partial item-number prefix (common for size/color/flavor variants)
        if not exact_candidates and len(item["item_number"]) >= 5:
            seen_ids = set()
            for pobs in obs_by_prefix5.get(item["item_number"][:5], []):
                if pobs["id"] not in seen_ids:
                    candidates.append((pobs, "partial_item"))
                    seen_ids.add(pobs["id"])

        # Fallback 2: match multi-size coupon book ads ("Item numbers vary", e.g., Huggies)
        if not candidates and keyword_obs:
            item_tokens = _receipt_brand_tokens(item)
            for kobs in keyword_obs:
                if _keyword_matches(item["item_number"], item_tokens, kobs):
                    candidates.append((kobs, "keyword"))

        for obs, match_type in candidates:
            promo_start = date.fromisoformat(obs["promo_start"])
            promo_end = date.fromisoformat(obs["promo_end"]) if obs["promo_end"] else None

            # Warehouse scoping: if observation targets a specific warehouse, match only that warehouse
            obs_wh = (obs["warehouse_code"] or "").strip().lstrip("#")
            item_wh = (item["warehouse_code"] or "").strip().lstrip("#")
            if obs_wh and item["channel"] == "warehouse" and item_wh and obs_wh.lstrip("0") != item_wh.lstrip("0"):
                continue

            # Online observations shouldn't auto-flag warehouse receipts unless explicitly nationwide/warehouse
            if obs["source"] == "online" and item["channel"] == "warehouse":
                continue

            # Promo must overlap with the receipt's adjustment window (or start before expires_on)
            if promo_start > expires_dt:
                continue
            if promo_end is not None and promo_end < purchase_dt:
                continue

            # Skip promos that already ended before today if no record exists
            existing = conn.execute(
                "SELECT id, status FROM adjustments WHERE receipt_item_id = ? AND observation_id = ?",
                (item["id"], obs["id"]),
            ).fetchone()

            savings_unit, total_savings, est_sale = compute_savings(item, obs)
            if total_savings < max(0.01, min_savings_amount):
                # If an old open row is now below threshold, leave resolved rows intact
                if existing and existing["status"] in {"eligible", "upcoming"}:
                    conn.execute("DELETE FROM adjustments WHERE id = ?", (existing["id"],))
                continue

            # Determine lifecycle status
            if expires_dt < today or (promo_end is not None and promo_end < today):
                target_status = "expired"
            elif promo_start > today:
                target_status = "upcoming"
            else:
                target_status = "eligible"

            stale.pop((item["id"], obs["id"]), None)
            if existing is None:
                if target_status == "expired":
                    continue  # don't clutter newly added items with long-dead promos
                conn.execute(
                    """
                    INSERT INTO adjustments (
                        receipt_item_id, observation_id, savings_per_unit,
                        total_savings, estimated_sale_price, status, match_type,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item["id"],
                        obs["id"],
                        savings_unit,
                        total_savings,
                        est_sale,
                        target_status,
                        match_type,
                        now_iso,
                        now_iso,
                    ),
                )
                created += 1
            else:
                if existing["status"] in {"adjusted", "dismissed"}:
                    continue
                if target_status == "expired" and existing["status"] != "expired":
                    expired_count += 1
                conn.execute(
                    """
                    UPDATE adjustments
                    SET savings_per_unit = ?, total_savings = ?, estimated_sale_price = ?,
                        status = ?, match_type = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (savings_unit, total_savings, est_sale, target_status, match_type, now_iso, existing["id"]),
                )
                updated += 1

    conn.executemany("DELETE FROM adjustments WHERE id = ?", ((i,) for i in stale.values()))

    # Also expire any adjustment whose receipt item passed expires_on even if observation disappeared
    cur = conn.execute(
        """
        UPDATE adjustments
        SET status = 'expired', updated_at = ?
        WHERE status IN ('eligible', 'upcoming')
          AND receipt_item_id IN (SELECT id FROM receipt_items WHERE expires_on < ?)
        """,
        (now_iso, today_str),
    )
    expired_count += cur.rowcount

    return {"created": created, "updated": updated, "expired": expired_count}
