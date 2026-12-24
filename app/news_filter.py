"""
news_filter.py — Kalender berita ekonomi berdampak tinggi EUR/USD dan analisis sentimen AI opsional.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from app.data_pipeline import ROOT

EVENTS_PATH = ROOT / "data/economic_events.json"


def _parse_utc(ts_str: str) -> datetime:
    dt = datetime.fromisoformat(str(ts_str).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _generate_upcoming_nfp(months_ahead: int = 4) -> list[dict]:
    """Menghasilkan jadwal NFP rutin (Jumat pertama tiap bulan 13:30 UTC) agar kalender tidak kedaluwarsa."""
    now = datetime.now(timezone.utc)
    year, month = now.year, now.month
    generated: list[dict] = []
    for offset in range(months_ahead):
        m = ((month - 1 + offset) % 12) + 1
        y = year + ((month - 1 + offset) // 12)
        for day in range(1, 8):
            dt = datetime(y, m, day, 13, 30, tzinfo=timezone.utc)
            if dt.weekday() == 4:
                generated.append({
                    "id": f"auto-nfp-{dt.strftime('%Y-%m-%d')}",
                    "timestamp_utc": dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "currency": "USD",
                    "impact": "HIGH",
                    "title": "US Non-Farm Payrolls (NFP Rutin)",
                    "description": "Rilis ketenagakerjaan AS tiap Jumat pertama bulan berjalan.",
                    "_dt": dt,
                })
                break
    return generated


def load_economic_events(path: Path = EVENTS_PATH) -> list[dict]:
    items: list[dict] = []
    if path.exists():
        with open(path, "r", encoding="utf-8") as f:
            items = json.load(f)
        for item in items:
            item["_dt"] = _parse_utc(item["timestamp_utc"])

    existing_dates = {item["_dt"].strftime("%Y-%m-%d") for item in items if "NFP" in item.get("title", "") or "Payroll" in item.get("title", "")}
    for nfp in _generate_upcoming_nfp():
        if nfp["_dt"].strftime("%Y-%m-%d") not in existing_dates:
            items.append(nfp)

    items.sort(key=lambda x: x["_dt"])
    return items


def _is_first_friday_nfp_window(dt: datetime, window_hours: float = 2.0) -> dict | None:
    """Mendeteksi jendela NFP rutin (Jumat pertama setiap bulan pukul 13:30 UTC)."""
    if dt.weekday() == 4 and 1 <= dt.day <= 7:
        nfp_dt = dt.replace(hour=13, minute=30, second=0, microsecond=0)
        diff_hours = abs((dt - nfp_dt).total_seconds()) / 3600.0
        if diff_hours <= window_hours:
            return {
                "id": f"auto-nfp-{dt.strftime('%Y-%m-%d')}",
                "timestamp_utc": nfp_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "currency": "USD",
                "impact": "HIGH",
                "title": "US Non-Farm Payrolls (Jadwal Rutin Jumat Pertama)",
                "description": "Jendela volatilitas tinggi rilis NFP bulanan.",
            }
    return None


def is_timestamp_blackout(dt: datetime, window_hours: float = 2.0) -> tuple[bool, str | None]:
    """Mengecek apakah suatu timestamp UTC berada dalam blackout window berita penting."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)

    for ev in load_economic_events():
        diff_h = abs((dt - ev["_dt"]).total_seconds()) / 3600.0
        if diff_h <= window_hours:
            return True, f"Blackout ±{int(window_hours)}j berita tinggi: {ev['title']} ({ev['currency']})."

    auto_nfp = _is_first_friday_nfp_window(dt, window_hours=window_hours)
    if auto_nfp:
        return True, f"Blackout ±{int(window_hours)}j: {auto_nfp['title']}."
    return False, None


def get_news_status(reference_ts: str | None = None, window_hours: float = 2.0) -> dict:
    """Mengembalikan status blackout dan daftar event terjadwal untuk API & UI."""
    now_dt = _parse_utc(reference_ts) if reference_ts else datetime.now(timezone.utc)
    events = load_economic_events()
    active: list[dict] = []
    upcoming: list[dict] = []
    recent: list[dict] = []

    for ev in events:
        diff_sec = (ev["_dt"] - now_dt).total_seconds()
        diff_hours = diff_sec / 3600.0
        clean_ev = {k: v for k, v in ev.items() if k != "_dt"}
        clean_ev["hours_from_ref"] = round(diff_hours, 1)
        if abs(diff_hours) <= window_hours:
            active.append(clean_ev)
        elif diff_hours > 0:
            upcoming.append(clean_ev)
        else:
            recent.append(clean_ev)

    auto_nfp = _is_first_friday_nfp_window(now_dt, window_hours=window_hours)
    if auto_nfp and not any("NFP" in e["title"] for e in active):
        auto_nfp["hours_from_ref"] = 0.0
        active.append(auto_nfp)

    is_blackout = len(active) > 0
    reason = (
        f"Sinyal ditahan (NO-TRADE): berdekatan dengan {active[0]['title']}."
        if is_blackout
        else "Tidak ada jendela blackout berita berdampak tinggi saat ini."
    )
    return {
        "reference_utc": now_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window_hours": window_hours,
        "is_blackout": is_blackout,
        "reason": reason,
        "active_events": active,
        "upcoming_events": upcoming[:10],
        "recent_events": list(reversed(recent[-5:])),
    }


def _lexicon_sentiment(text: str) -> dict:
    """Analyzer lokal deterministik (tanpa API key) untuk menilai sentimen makro berita."""
    low = text.lower()
    usd_hawk_kw = [
        "fed hike", "hawkish fed", "fomc hike", "strong nfp", "hot cpi", "inflation rises",
        "yields surge", "usd strengthens", "dollar rally", "rate hike", "suku bunga the fed naik",
        "inflasi as meningkat", "dolar menguat", "tenaga kerja as kuat", "powell hawkish",
    ]
    eur_hawk_kw = [
        "ecb hike", "hawkish ecb", "euro strengthens", "eurozone inflation", "lagarde hawkish",
        "ecb menahan pemangkasan", "euro menguat", "ekonomi zona euro membaik", "fed cut",
        "dovish fed", "pemangkasan suku bunga the fed", "dolar melemah", "nfp lemah",
    ]
    risk_kw = [
        "fomc", "nfp", "cpi", "ecb", "breaking", "emergency", "war", "geopolitical",
        "spike", "volatility", "volatilitas tinggi", "keputusan suku bunga",
    ]

    score_usd = sum(1 for kw in usd_hawk_kw if kw in low)
    score_eur = sum(1 for kw in eur_hawk_kw if kw in low)
    score_risk = sum(1 for kw in risk_kw if kw in low)

    if score_risk >= 2 and abs(score_usd - score_eur) == 0:
        bias = "HIGH_VOLATILITY_RISK"
        conf = "tinggi"
        summary = "Teks mengandung pemicu volatilitas makro besar tanpa arah dominan; rawan whipsaw."
    elif score_usd > score_eur:
        bias = "HAWKISH_USD"
        conf = "sedang" if score_usd == 1 else "tinggi"
        summary = "Sentimen makro condong menguatkan USD (berpotensi menekan EUR/USD turun)."
    elif score_eur > score_usd:
        bias = "HAWKISH_EUR"
        conf = "sedang" if score_eur == 1 else "tinggi"
        summary = "Sentimen makro condong menguatkan EUR atau melemahkan USD (mendukung EUR/USD naik)."
    else:
        bias = "NETRAL"
        conf = "rendah"
        summary = "Tidak ada katalis arah EUR atau USD yang dominan dalam teks berita."

    caution = (
        "Analisis berbasis kata kunci lokal. Jangan jadikan sentimen berita sebagai satu-satunya pemicu entry; "
        "pastikan spread stabil dan bukan di menit rilis."
    )
    return {
        "mode": "local_lexicon",
        "bias": bias,
        "confidence": conf,
        "summary": summary,
        "caution": caution,
        "should_pause_trade": bias == "HIGH_VOLATILITY_RISK" or score_risk >= 2,
    }


def analyze_news_sentiment(
    text: str,
    api_key: str | None = None,
    provider: str = "gemini",
    model: str | None = None,
) -> dict:
    """
    Meringkas sentimen makro berita EUR/USD.
    Aturan keamanan model: LLM hanya mengeluarkan label sentimen terstruktur dan ringkasan risiko,
    dilarang memprediksi angka harga atau lot.
    """
    clean_text = (text or "").strip()
    if len(clean_text) < 10:
        raise ValueError("Teks berita minimal 10 karakter.")

    key = (api_key or "").strip()
    if not key:
        if provider == "gemini":
            key = os.getenv("GEMINI_API_KEY", "").strip()
        elif provider == "openai":
            key = os.getenv("OPENAI_API_KEY", "").strip()

    if not key:
        return _lexicon_sentiment(clean_text)

    system_prompt = (
        "Kamu adalah analis makroekonomi EUR/USD yang konservatif. "
        "Tugasmu HANYA merangkum sentimen teks berita menjadi JSON valid dengan key: "
        '{"bias": "HAWKISH_USD|HAWKISH_EUR|NETRAL|HIGH_VOLATILITY_RISK", '
        '"confidence": "rendah|sedang|tinggi", "summary": "maks 2 kalimat Bahasa Indonesia", '
        '"caution": "1 kalimat peringatan risiko", "should_pause_trade": true/false}. '
        "DILARANG menyebut target angka harga EUR/USD atau menyuruh beli/jual pasti."
    )

    try:
        if provider == "openai":
            resp = httpx.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={
                    "model": "gpt-4o-mini",
                    "temperature": 0.1,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": clean_text[:3000]},
                    ],
                },
                timeout=20.0,
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            mode_label = "llm_openai"
        else:
            allowed_gemini = {
                "gemini-3.8-flash",
                "gemini-3.7-flash",
                "gemini-3.6-flash",
                "gemini-3.5-flash",
                "gemini-3.5-flash-lite",
                "gemini-3.1-flash-lite",
                "gemini-3.1-pro-preview",
                "gemini-3-flash-preview",
                "gemini-2.5-flash",
                "gemini-2.5-pro",
                "gemini-2.0-flash",
            }
            selected_model = model if model in allowed_gemini else "gemini-3.5-flash"
            candidates = [selected_model]
            for fb_model in ("gemini-3.5-flash", "gemini-3.1-flash-lite"):
                if fb_model not in candidates:
                    candidates.append(fb_model)

            parsed = None
            used_model = selected_model
            fallback_note = None
            last_exc: Exception | None = None

            for idx, candidate_model in enumerate(candidates):
                try:
                    resp = httpx.post(
                        f"https://generativelanguage.googleapis.com/v1beta/models/{candidate_model}:generateContent?key={key}",
                        headers={"Content-Type": "application/json"},
                        json={
                            "contents": [{"parts": [{"text": f"{system_prompt}\n\nBerita:\n{clean_text[:3000]}"}]}],
                            "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"},
                        },
                        timeout=12.0,
                    )
                    resp.raise_for_status()
                    raw_txt = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                    m = re.search(r"\{.*\}", raw_txt, re.S)
                    parsed = json.loads(m.group(0) if m else raw_txt)
                    used_model = candidate_model
                    if idx > 0 and last_exc is not None:
                        err_code = getattr(getattr(last_exc, "response", None), "status_code", None)
                        reason = f"HTTP {err_code}" if err_code else type(last_exc).__name__
                        fallback_note = f"Model {selected_model} sedang sibuk/gagal ({reason}), otomatis dialihkan ke {candidate_model}."
                    break
                except httpx.HTTPStatusError as exc:
                    last_exc = exc
                    if exc.response.status_code in {429, 503, 404} and idx + 1 < len(candidates):
                        continue
                    raise
                except httpx.TimeoutException as exc:
                    last_exc = exc
                    if idx + 1 < len(candidates):
                        continue
                    raise

            if parsed is None:
                raise last_exc or RuntimeError("Gagal memanggil Gemini API.")
            mode_label = "llm_gemini"

        allowed_bias = {"HAWKISH_USD", "HAWKISH_EUR", "NETRAL", "HIGH_VOLATILITY_RISK"}
        bias = str(parsed.get("bias", "NETRAL")).upper()
        if bias not in allowed_bias:
            bias = "NETRAL"
        result = {
            "mode": mode_label,
            "model_used": used_model if provider != "openai" else "gpt-4o-mini",
            "bias": bias,
            "confidence": str(parsed.get("confidence", "sedang")).lower(),
            "summary": str(parsed.get("summary", ""))[:400],
            "caution": str(parsed.get("caution", "Tetap patuhi filter blackout dan manajemen risiko."))[:300],
            "should_pause_trade": bool(parsed.get("should_pause_trade", bias == "HIGH_VOLATILITY_RISK")),
        }
        if provider != "openai" and fallback_note:
            result["fallback_note"] = fallback_note
        return result
    except Exception as exc:
        fallback = _lexicon_sentiment(clean_text)
        err_code = getattr(getattr(exc, "response", None), "status_code", None)
        reason = f"HTTP {err_code}" if err_code else type(exc).__name__
        fallback["fallback_note"] = f"Panggilan LLM gagal ({reason}), beralih ke analyzer lokal."
        return fallback
