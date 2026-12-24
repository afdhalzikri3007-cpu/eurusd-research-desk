import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


@pytest.mark.parametrize("path", ["/", "/trading", "/backtest", "/akademik", "/berita"])
def test_multipage_routes_return_200(path):
    res = client.get(path)
    assert res.status_code == 200
    assert "text/html" in res.headers.get("content-type", "")


def test_health_and_audit_endpoints():
    h = client.get("/api/health")
    assert h.status_code == 200
    hd = h.json()
    assert hd["status"] == "ok"
    assert hd["models_ready"]["v3_h4"] is True
    assert hd["models_ready"]["v3_d1"] is True
    assert hd["models_ready"]["academic_jb16"] is True
    assert hd["default_risk"]["balance"] == 1000.0
    assert hd["default_risk"]["risk_pct"] == 1.0

    au = client.get("/api/audit")
    assert au.status_code == 200
    aud = au.json()
    assert aud["leakage_audit"]["legacy_daily"]["leakage_detected"] is True
    assert aud["leakage_audit"]["v3_h4"]["leakage_detected"] is False
    assert aud["leakage_audit"]["v3_d1"]["leakage_detected"] is False


@pytest.mark.parametrize("tf", ["H4", "D1"])
def test_latest_and_predict_valid(tf):
    lat = client.get(f"/api/latest?tf={tf}")
    assert lat.status_code == 200
    bar = lat.json()
    assert bar["timeframe"] == tf
    assert len(bar["recent_bars"]) >= 5

    res = client.post("/api/predict", json={
        "timeframe": tf,
        "timestamp": bar["timestamp"],
        "open": bar["open"],
        "high": bar["high"],
        "low": bar["low"],
        "close": bar["close"],
        "balance": 1000,
        "risk_pct": 1.0,
        "threshold": 0.53,
        "use_news_filter": False,
    })
    assert res.status_code == 200
    d = res.json()
    assert d["signal"]["decision"] in {"BUY", "SELL", "NO-TRADE"}
    assert 0.0 <= d["signal"]["p_up"] <= 1.0
    assert d["trade_plan"]["rr_ratio"] >= 1.0
    assert len(d["top_factors"]) >= 3


@pytest.mark.parametrize("payload,err_field", [
    ({"timeframe": "H4", "timestamp": "2026-12-26T00:00:00Z", "open": 1.05, "high": 1.06, "low": 1.04, "close": 1.05}, "timestamp"),
    ({"timeframe": "H4", "timestamp": "2026-12-24T00:00:00Z", "open": 1.05, "high": 1.03, "low": 1.04, "close": 1.05}, "high"),
    ({"timeframe": "H4", "timestamp": "2026-12-24T00:00:00Z", "open": "abc", "high": 1.06, "low": 1.04, "close": 1.05}, "open"),
])
def test_predict_invalid_422(payload, err_field):
    res = client.post("/api/predict", json=payload)
    assert res.status_code == 422
    assert err_field in res.json()["errors"]


def test_backtest_endpoint_and_risk_calc():
    bt = client.get("/api/backtest?tf=H4&balance=1000&risk_pct=1.0&spread_pips=1.2&slippage_pips=0.2&threshold=0.53")
    assert bt.status_code == 200
    b = bt.json()
    assert b["timeframe"] == "H4"
    assert b["net_metrics"]["final_equity"] <= b["gross_metrics"]["final_equity"]

    rc = client.post("/api/risk-calc", json={
        "entry": 1.0850, "atr_pips": 25.0, "sl_atr_mult": 1.2, "tp_atr_mult": 2.0,
        "balance": 1000.0, "risk_pct": 1.0, "side": "BUY",
    })
    assert rc.status_code == 200
    r = rc.json()
    assert r["sl_pips"] == 30.0
    assert r["tp_pips"] == 50.0
    assert r["lot_size"] == 0.03


def test_news_and_sentiment_endpoints(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    n_blk = client.get("/api/news?reference_ts=2027-01-08T13:30:00Z")
    assert n_blk.status_code == 200
    assert n_blk.json()["is_blackout"] is True

    sent = client.post("/api/news/analyze", json={
        "text": "Hot US CPI inflation rises and Fed rate hike expectations strengthen the dollar."
    })
    assert sent.status_code == 200
    assert sent.json()["mode"] == "local_lexicon"
    assert sent.json()["bias"] == "HAWKISH_USD"


def test_gemini_503_fallback_to_35_flash(monkeypatch):
    import httpx
    from app import news_filter

    calls = []

    def fake_post(url, **kwargs):
        calls.append(url)
        req = httpx.Request("POST", url)
        if "gemini-3.8-flash" in url:
            return httpx.Response(503, request=req, json={"error": {"code": 503, "message": "high demand"}})
        return httpx.Response(
            200,
            request=req,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": '{"bias": "HAWKISH_USD", "confidence": "tinggi", "summary": "The Fed hawkish.", "caution": "Waspada volatilitas.", "should_pause_trade": false}'
                                }
                            ]
                        }
                    }
                ]
            },
        )

    monkeypatch.setattr(news_filter.httpx, "post", fake_post)
    res = news_filter.analyze_news_sentiment(
        "The Fed signaled higher interest rates due to inflation.",
        api_key="dummy-key-123",
        provider="gemini",
        model="gemini-3.8-flash",
    )
    assert len(calls) == 2
    assert "gemini-3.8-flash" in calls[0]
    assert "gemini-3.5-flash" in calls[1]
    assert res["mode"] == "llm_gemini"
    assert res["model_used"] == "gemini-3.5-flash"
    assert "HTTP 503" in res.get("fallback_note", "")


def test_academic_jb16_preservation_parity():
    info = client.get("/api/academic/info")
    assert info.status_code == 200
    samples = info.json()["samples"]
    assert len(samples) >= 1

    # Bandingkan output endpoint /api/academic/predict terhadap sampel JB16
    s = samples[0]
    res = client.post("/api/academic/predict", json=s)
    assert res.status_code == 200
    d = res.json()
    assert d["mode"] == "academic_jb16_original"
    assert d["direction"] in {"Naik", "Turun"}
    assert "Close_Position" in d["derived_features"]
    assert "Daily_Return" in d["derived_features"]

    bad = client.post("/api/academic/predict", json={"date": "", "open": 1.05, "high": 1.04, "low": 1.04, "close": 1.05})
    assert bad.status_code == 422
    assert "date" in bad.json()["errors"]


def test_dynamic_nfp_and_mt5_fallback():
    from app.news_filter import load_economic_events
    from app.data_pipeline import fetch_mt5_1h

    events = load_economic_events()
    assert any("NFP" in e.get("title", "") or "Payroll" in e.get("title", "") for e in events)

    with pytest.raises(RuntimeError):
        fetch_mt5_1h("EURUSD", bars=10)


def test_sqlite_journal_crud_and_exports(tmp_path, monkeypatch):
    import app.journal as journal_mod

    db_file = tmp_path / "test_journal.db"
    monkeypatch.setattr(journal_mod, "DEFAULT_JOURNAL_DB", db_file)

    # Awal kosong
    r0 = client.get("/api/journal")
    assert r0.status_code == 200
    assert r0.json()["items"] == []

    # Tambah catatan
    payload = {
        "timestamp": "2026-12-24T04:00:00+00:00",
        "timeframe": "H4",
        "decision": "SELL",
        "p_up": 0.47,
        "entry": 1.06895,
        "sl": 1.07094,
        "tp": 1.06563,
        "lot": 0.05,
        "rr": 1.67,
    }
    r1 = client.post("/api/journal", json=payload)
    assert r1.status_code == 201
    entry_id = r1.json()["id"]
    assert r1.json()["status"] == "OPEN"

    # Update status menjadi WIN
    r2 = client.patch(f"/api/journal/{entry_id}", json={"status": "WIN"})
    assert r2.status_code == 200
    assert r2.json()["status"] == "WIN"

    # Cek statistik
    r3 = client.get("/api/journal")
    assert r3.status_code == 200
    stats = r3.json()["stats"]
    assert stats["total"] == 1
    assert stats["closed"] == 1
    assert stats["win_rate"] == 100.0
    assert stats["total_r"] == 1.67

    # Ekspor CSV
    csv_res = client.get("/api/journal/export/csv")
    assert csv_res.status_code == 200
    assert "text/csv" in csv_res.headers["content-type"]
    assert "2026-12-24T04:00:00+00:00" in csv_res.text

    # Ekspor PDF
    pdf_res = client.get("/api/journal/export/pdf")
    assert pdf_res.status_code == 200
    assert pdf_res.headers["content-type"] == "application/pdf"
    assert pdf_res.content.startswith(b"%PDF")

    # Hapus semua
    del_res = client.delete("/api/journal")
    assert del_res.status_code == 200
    assert del_res.json()["cleared"] == 1
