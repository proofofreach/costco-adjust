"""End-to-end FastAPI tests (API flow, auth, upload validation, retention, CSV export)."""

from datetime import date, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.db import get_conn, init_db
from app.main import create_app
from app.services.retention import cleanup_expired_files


def _client(tmp_path: Path, **overrides) -> tuple[TestClient, Settings]:
    cfg = Settings(
        data_dir=tmp_path / "data",
        sync_interval_minutes=0,
        enable_coupon_feed_sync=False,
        **overrides,
    )
    app = create_app(cfg)
    return TestClient(app), cfg


def test_full_receipt_deal_checkoff_and_csv_flow(tmp_path: Path):
    client, cfg = _client(tmp_path)
    with client:
        # 1. Health & default placeholder warehouse
        h = client.get("/api/health")
        assert h.status_code == 200
        assert h.json()["status"] == "ok"

        whs = client.get("/api/warehouses").json()["warehouses"]
        codes = [w["code"] for w in whs]
        assert "1001" in codes

        # 2. Parse text receipt (15 days ago so always inside 30-day window)
        bought = (cfg.today() - timedelta(days=15)).isoformat()
        sample_text = f"""COSTCO WHOLESALE #1001
{bought}
1648210  HUGGIES PLUS SZ 4   49.99 N
"""
        parsed = client.post("/api/receipts/parse-text", json={"text": sample_text}).json()
        assert len(parsed["items"]) == 1
        assert parsed["items"][0]["item_number"] == "1648210"

        # 3. Save receipt
        saved = client.post(
            "/api/receipts",
            json={
                "purchase_date": bought,
                "warehouse_id": parsed["warehouse_id"],
                "channel": "warehouse",
                "source": "paste_text",
                "items": parsed["items"],
            },
        )
        assert saved.status_code == 200

        # 4. Bulk import coupon book deal (auto-creates adjustment match!)
        imp = client.post(
            "/api/deals/import-text",
            json={
                "text": "1648210 Huggies Plus Diapers - $10.00 off",
                "source": "coupon_book",
                "promo_start": cfg.today().isoformat(),
                "promo_end": (cfg.today() + timedelta(days=20)).isoformat(),
            },
        ).json()
        assert imp["imported"] == 1
        assert imp["matcher"]["created"] == 1

        # 5. Summary & HTML pages render cleanly
        summary = client.get("/api/summary").json()
        assert summary["eligible_count"] == 1
        assert summary["eligible_total"] == 10.0

        for path in ("/", "/receipts", "/deals", "/history", "/settings"):
            resp = client.get(path)
            assert resp.status_code == 200, f"{path} failed"

        # 6. Check off as Adjusted
        adj_id = summary["top_items"][0]["id"]
        act = client.post(
            f"/api/adjustments/{adj_id}/action",
            json={"action": "adjusted", "actual_refund": 10.00},
        )
        assert act.status_code == 200
        assert client.get("/api/summary").json()["lifetime_saved"] == 10.0

        # 7. CSV export contains record
        csv_resp = client.get("/api/history/export.csv")
        assert csv_resp.status_code == 200
        assert "1648210" in csv_resp.text


def test_security_auth_and_upload_validation(tmp_path: Path):
    client, cfg = _client(tmp_path, api_key="secret-test-key", app_password="pw")
    with client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/summary").status_code == 401
        assert client.get("/api/summary", headers={"X-API-Key": "wrong"}).status_code == 401
        assert client.get("/api/summary", headers={"X-API-Key": "secret-test-key"}).status_code == 200

        # Disallow executable upload extension
        bad = client.post(
            "/api/receipts/parse-upload",
            headers={"X-API-Key": "secret-test-key"},
            files={"file": ("evil.sh", b"#!/bin/sh", "text/plain")},
        )
        assert bad.status_code == 400

        # Reject fake PNG bytes
        fake_png = client.post(
            "/api/receipts/parse-upload",
            headers={"X-API-Key": "secret-test-key"},
            files={"file": ("fake.png", b"not-an-image", "image/png")},
        )
        assert fake_png.status_code == 400


def test_raw_file_retention_cleanup(tmp_path: Path):
    cfg = Settings(data_dir=tmp_path / "data", sync_interval_minutes=0)
    init_db(cfg)
    f = cfg.uploads_dir / "old_receipt.txt"
    f.write_text("sample", encoding="utf-8")
    expired_date = (date.today() - timedelta(days=1)).isoformat()
    with get_conn(cfg.db_path) as conn:
        conn.execute(
            """
            INSERT INTO receipts (purchase_date, channel, source, stored_filename, raw_file_expires_at, created_at)
            VALUES (?, 'warehouse', 'upload_pdf', 'old_receipt.txt', ?, '2026-01-01T00:00:00')
            """,
            (date.today().isoformat(), expired_date),
        )
        cleaned = cleanup_expired_files(conn, cfg.uploads_dir, date.today())
        assert cleaned == 1
        assert not f.exists()
        row = conn.execute("SELECT stored_filename FROM receipts").fetchone()
        assert row["stored_filename"] == ""


def test_coupon_name_matching_rejects_generic_words_and_conflicting_numbers(tmp_path: Path):
    """A missed SKU, generic overlap or stale suggestion must not inflate savings."""
    from app.repositories import upsert_keyword_observation
    from app.services.coupon_ocr import extract_brand_keywords

    client, cfg = _client(tmp_path)
    with client:
        today = cfg.today().isoformat()
        with get_conn(cfg.db_path) as conn:
            for title, discount in [
                ("Chobani 20g Protein Lowfat Greek Yogurt Variety pack, 16/6.7 1920008 oz", 6),
                ("Pampers Swaddlers Diapers", 8),
                ("Huggies® Plus Diapers", 10),
            ]:
                upsert_keyword_observation(
                    conn, item_name=title, keywords=extract_brand_keywords(title),
                    discount_amount=discount, promo_start=today, promo_end=None,
                    source="coupon_book", source_url="", notes="", now_iso=cfg.now_iso(),
                )
        response = client.post("/api/receipts", json={
            "purchase_date": today,
            "items": [
                {"item_number": number, "clean_name": name, "unit_price_paid": 20}
                for number, name in [
                    ("1048072", "GREEK YOGURT"), ("1234567", "Chobani Greek Yogurt"),
                    ("1920008", "Chobani Greek Yogurt"), ("1648210", "HUGGIES DIAPERS"),
                    ("7654321", "OTHER DIAPERS"),
                ]
            ],
        })
        assert response.status_code == 200
        def matches():
            return {(row["item_number"], row["total_savings"])
                    for row in client.get("/api/adjustments").json()["items"]}

        assert matches() == {("1920008", 6), ("1648210", 10)}
        with get_conn(cfg.db_path) as conn:
            conn.execute("""UPDATE adjustments SET receipt_item_id =
                (SELECT id FROM receipt_items WHERE item_number = '1048072')
                WHERE total_savings = 6""")
        assert client.get("/").status_code == 200
        assert matches() == {("1920008", 6), ("1648210", 10)}
        assert client.get("/api/summary").json()["eligible_total"] == 16


def test_coupon_titles_with_short_brands_and_promotional_prefixes(tmp_path: Path):
    """Check cached OCR titles, including brand words absent from stored keywords."""
    from app.repositories import upsert_keyword_observation
    from app.services.coupon_ocr import extract_brand_keywords

    client, cfg = _client(tmp_path)
    with client:
        today = cfg.today().isoformat()
        titles = [
            "Tide® Laundry Detergent PODS Meadow, Spring 156 ct",
            "Light Downy MORE BEADS Laundry Scent Downy Booster Beads",
            "Lee Youth | Jogger 2 pk",
            "ON ANY SET OF 4 Cost Bridgestone Tires",
            "Greek Yogurt",
            "Greek Yogurt Chobani",
        ]
        with get_conn(cfg.db_path) as conn:
            for discount, title in enumerate(titles, 1):
                upsert_keyword_observation(
                    conn, item_name=title, keywords=extract_brand_keywords(title),
                    discount_amount=discount, promo_start=today, promo_end=None,
                    source="coupon_book", source_url="", notes="", now_iso=cfg.now_iso(),
                )
        names = [
            "TIDE LAUNDRY DETERGENT", "DOWNY SCENT BEADS", "LEE JOGGER",
            "BRIDGESTONE TIRES", "GREEK YOGURT", "KS GREEK YOGURT",
            "KS LAUNDRY DETERGENT", "FLEECE JOGGER", "MICHELIN TIRES",
            "CHOBANI GREEK YOGURT", "LEE SHIRT",
        ]
        response = client.post("/api/receipts", json={
            "purchase_date": today,
            "items": [
                {"item_number": str(i), "clean_name": name, "unit_price_paid": 25}
                for i, name in enumerate(names, 1000000)
            ],
        })
        assert response.status_code == 200
        rows = client.get("/api/adjustments?status=eligible,expired").json()["items"]
        assert {(row["clean_name"], row["deal_item_name"]) for row in rows} == {
            (names[i], titles[i]) for i in range(4)
        } | {(names[9], titles[5])}
