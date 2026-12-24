# EUR/USD Research Workstation (v3) & Originalitas RPL3504 (JB16)

Platform web multi-halaman berbasis FastAPI dengan arsitektur **Dual-Layer**:
1. **Lapisan 1 — Originalitas 100% RPL3504 (`/akademik`):** Mempertahankan utuh prototipe tugas kuliah **JB16 (`SVC(kernel='linear', C=0.1)` + `Ridge(alpha=0.1)`)** dan pemetaan modul PDF dosen (`JS04`–`JS16`).
2. **Lapisan 2 — Trading Decision-Support Workstation (`v3`):** Pipeline riset bebas kebocoran data pada timeframe **`H4` (4-Jam)** dan **`D1` (Harian)** dari re-agregasi **`yfinance 1h`**, dilengkapi kalibrasi probabilitas, sinyal 3-zona (`BUY` / `SELL` / `NO-TRADE`), kalkulator risiko/lot (`$1.000` / `1%`), *walk-forward backtest*, filter berita makro, analisis sentimen AI opsional, dan Jurnal *Paper Trading*.

> **Catatan Kejujuran:** Dataset harian lama Yahoo Finance (`EURUSD=X 1d`) memiliki 73,5% baris `Close == Open` sehingga memicu kebocoran korelasi midpoint `+0,81`. Pada versi `v3`, feed dibersihkan melalui re-agregasi `1h -> H4` (4.268 bar, `Close == Open` 4,48%) dan `1h -> D1` (701 bar, `Close == Open` 1,85%). Hasil prediksi arah menjadi jujur mendekati kondisi pasar nyata dan selalu membutuhkan disiplin *paper trading* 4–12 minggu sebelum penggunaan akun riil.

## Menjalankan Aplikasi
Gunakan Python 3.10–3.12:

```bash
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python train_v3.py              # (Opsional jika ingin melatih ulang model H4 & D1)
uvicorn app.main:app --reload
```

Buka `http://127.0.0.1:8000` di browser. Jalankan seluruh pengujian dengan:
```bash
python -m pytest -v
```

## Opsional: API Key Sentimen AI & Koneksi MetaTrader 5 (MT5)
1. **API Key Sentimen AI (`/berita`):**
   - Salin `.env.example` menjadi `.env`.
   - Isi `GEMINI_API_KEY=...` atau `OPENAI_API_KEY=...` lalu restart server.
   - Jika dikosongkan, halaman `/berita` otomatis menggunakan analyzer leksikal lokal.
2. **Integrasi MetaTrader 5 (MT5):**
   - Pastikan aplikasi **MetaTrader 5 Desktop** terpasang dan login di Windows.
   - Pasang paket Python MT5: `pip install MetaTrader5`.
   - Di `.env`, atur `EURUSD_FEED_SOURCE=auto` (atau `mt5`) dan `MT5_SYMBOL=EURUSD` (sesuaikan jika broker memakai akhiran seperti `EURUSDm`).
   - Saat MT5 tidak aktif, sistem otomatis memakai cache `yfinance 1h` tanpa error.

## Struktur Halaman & Modul
- `/` (`index.html`): Beranda & ringkasan kondisi `H4`/`D1` serta status berita.
- `/trading` (`trading.html`): Workstation Sinyal `H4`/`D1`, Kalkulator Lot/SL/TP berbasis ATR, grafik candle, & Jurnal Paper Trading (`localStorage` + ekspor CSV).
- `/backtest` (`backtest.html`): Simulator *Walk-Forward Out-of-Sample* (memotong spread, komisi, slippage), kurva ekuitas Gross vs Net, & Audit Kebocoran Data (*Before vs After Fix*).
- `/akademik` (`akademik.html`): Prototipe Original RPL3504 (`JB16`) + Peta Modul PDF Dosen.
- `/berita` (`berita.html`): Kalender Berita Ekonomi berdampak tinggi (`FOMC`, `NFP`, `CPI`, `ECB`) & Analisis Sentimen AI Opsional (dengan fallback leksikal lokal tanpa API key).
- `app/data_pipeline.py`: Unduh & cache `1h`, re-agregasi `H4`/`D1`, serta audit kebocoran data.
- `app/features.py`: Fitur teknikal *causal* dan stasioner (`v3`).
- `app/risk.py`, `app/backtest.py`, `app/news_filter.py`, `app/academic.py`: Engine risiko, simulator backtest, filter berita, dan modul pelestarian JB16.
- `models/academic_jb16/` & `models/model_v3_*.joblib`: Artifak model terpisah antara mode akademik JB16 dan riset trading `v3`.
