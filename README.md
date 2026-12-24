# EUR/USD Studio — Riset Trading (v3) & Originalitas RPL3504 (JB16)

Aplikasi web berbasis **FastAPI** untuk memprediksi arah pergerakan **EUR/USD** dengan dua mode terpisah dalam satu antarmuka:

1. **Mode Kuliah — Originalitas 100% RPL3504 (`/akademik`)**  
   Mempertahankan utuh prototipe tugas kelompok **JB16** (`SVC(kernel='linear', C=0.1, probability=True)` dan `Ridge(alpha=0.1)`) beserta pemetaan modul praktikum Machine Learning (`JS04`–`JS16`).
2. **Mode Trading — Decision-Support Workstation (`v3`, H4 & D1)**  
   Pipeline riset bebas kebocoran data dari re-agregasi candle 1-jam (`yfinance 1h` atau MetaTrader 5 opsional) pada timeframe **H4 (4-Jam)** dan **D1 (Harian)**. Dilengkapi sinyal 3-zona (`BUY` / `SELL` / `NO-TRADE`), kalkulator risiko & ukuran lot berbasis ATR, *walk-forward backtest*, filter berita makro, analisis sentimen AI opsional, serta **Jurnal Paper Trading** (tersimpan di SQLite lokal dengan ekspor CSV & PDF).

---

## Kejujuran Data & Perbandingan Metrik Model

Salah satu temuan utama proyek ini adalah perbedaan antara dataset harian mentah dan dataset hasil re-agregasi per jam yang bersih:

| Mode / Model | Sumber Data | Metrik Uji (Out-of-Sample) | Catatan Penting |
| :--- | :--- | :--- | :--- |
| **Mode Kuliah (JB16)**<br>`SVC(linear, C=0.1)` & `Ridge(alpha=0.1)` | `eurusd_jb16.csv`<br>(830 latih / 208 uji) | • Akurasi arah: **79,33%**<br>• ROC-AUC: **0,8627** · F1 Macro: **0,7886**<br>• Regresi Close: **MAE 0,00199**, **RMSE 0,00274**, **R² 0,9848** | Dataset harian lama Yahoo Finance memiliki ~73,5% baris `Close == Open` (kebocoran korelasi midpoint `+0,77`–`+0,81`). Dipertahankan utuh khusus untuk bukti originalitas tugas kuliah. |
| **Mode Trading v3 (H4)**<br>`LogisticRegression(C=1.0)` | Re-agregasi `1h -> H4`<br>(Yahoo Finance / MT5) | • Akurasi arah: **55,69%**<br>• Baseline mayoritas: **55,69%**<br>• ROC-AUC: **0,4969** | Kebocoran dihilangkan. Hasil mencerminkan kondisi pasar forex yang sangat efisien sehingga keputusan entry tetap mengandalkan manajemen risiko dan filter berita. |
| **Mode Trading v3 (D1)**<br>`SVC(linear, C=0.1)` | Re-agregasi `1h -> D1`<br>(Yahoo Finance / MT5) | • Akurasi arah: **57,25%**<br>• Baseline mayoritas: **57,25%**<br>• ROC-AUC: **0,4512** | Sama seperti H4, angka akurasi jujur tanpa kebocoran data. |

> **Disclaimer:** Aplikasi ini adalah **alat bantu riset dan edukasi**, bukan penasihat keuangan ataupun robot auto-trading. Selalu lakukan uji demo (*paper trading*) minimal **4–12 minggu** sebelum mempertimbangkan penggunaan modal riil.

---

## Halaman Web & Fitur Utama

| Rute | Halaman | Fungsi Utama |
| :--- | :--- | :--- |
| `/` | **Beranda** | Ringkasan status feed bebas kebocoran, akurasi jujur H4/D1, status jendela berita hari ini, harga candle terbaru, dan pintasan menuju Mode Kuliah maupun Mode Trading. |
| `/trading` | **Sinyal Trading** | Prediksi 3-zona (`BUY` / `SELL` / `NO-TRADE`), grafik candlestick, kalkulator ukuran lot, Stop Loss & Take Profit berbasis ATR (preset `$1.000` / risiko `1%`), serta **Jurnal Paper Trading** (SQLite + ekspor CSV/PDF). |
| `/backtest` | **Backtest & Audit** | Simulator *walk-forward out-of-sample* yang memperhitungkan spread, komisi, dan slippage broker, kurva ekuitas Gross vs Net, serta audit kebocoran data (*Before vs After Fix*). |
| `/akademik` | **Akademik (JB16)** | Demo interaktif model original tugas kelompok RPL3504, metrik asli JB16, contoh data uji, dan peta kesesuaian terhadap modul PDF dosen. |
| `/berita` | **Berita & Sentimen AI** | Pemeriksa jendela *blackout* event berdampak tinggi (`NFP`, `FOMC`, `CPI`, `ECB`) dan analisis sentimen berita menggunakan API Gemini/OpenAI (opsional) atau analyzer leksikal lokal. |

Semua halaman mendukung **Theme & Layout Switcher** di bilah navigasi (ganti tema **Dark / Light** dan tata letak **Sidebar / Topnav**).

---

## Cara Menjalankan Aplikasi

Gunakan **Python 3.10–3.12**.

### 1. Siapkan Environment & Dependensi
```bash
# Masuk ke folder proyek
cd eurusd-web

# Buat dan aktifkan virtual environment
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # macOS / Linux

# Pasang seluruh paket yang dibutuhkan
pip install -r requirements.txt
```

### 2. Jalankan Server Web
```bash
uvicorn app.main:app --reload
```
Buka **`http://127.0.0.1:8000`** di browser.

*(Opsional)* Jika ingin melatih ulang model trading `v3` H4 & D1 dari data terbaru:
```bash
python train_v3.py
```

### 3. Jalankan Pengujian Otomatis
```bash
python -m pytest -v
```

---

## Konfigurasi Opsional (`.env`)

Salin file `.env.example` menjadi `.env` di root `eurusd-web/` apabila Anda ingin mengaktifkan fitur tambahan:

```env
# Opsional: untuk analisis sentimen AI di halaman /berita
GEMINI_API_KEY=
OPENAI_API_KEY=

# Opsional: sumber feed candle 1h (auto | mt5 | yfinance)
EURUSD_FEED_SOURCE=auto
MT5_SYMBOL=EURUSD
```

1. **Sentimen AI (`/berita`):**  
   Jika `GEMINI_API_KEY` atau `OPENAI_API_KEY` kosong, halaman `/berita` tetap berjalan normal menggunakan analyzer leksikal lokal (tanpa koneksi LLM eksternal).
2. **Integrasi MetaTrader 5 (MT5, khusus Windows):**  
   - Pastikan aplikasi **MetaTrader 5 Desktop** sudah login di Windows.
   - Pasang paket Python MT5: `pip install MetaTrader5`.
   - Atur `EURUSD_FEED_SOURCE=auto` (atau `mt5`) dan sesuaikan `MT5_SYMBOL` jika broker memakai akhiran (misalnya `EURUSDm`).
   - Jika MT5 tidak aktif, sistem otomatis memakai cache `yfinance 1h` tanpa error.

---

## Daftar Endpoint API Utama

| Method & Path | Keterangan |
| :--- | :--- |
| `GET /api/health` | Status server, ketersediaan model `v3`, dan versi aplikasi. |
| `GET /api/latest` | Ringkasan candle terbaru, indikator ATR/RSI, dan status feed `H4` & `D1`. |
| `POST /api/predict` | Prediksi arah dan rencana trading 3-zona untuk input candle tertentu. |
| `POST /api/risk-calc` | Menghitung ukuran lot, jarak SL/TP, dan risiko dalam USD dari parameter modal & ATR. |
| `GET /api/backtest` | Menjalankan simulasi *walk-forward backtest* dengan parameter spread, komisi, slippage, dan threshold. |
| `GET /api/audit` | Mengambil hasil audit kebocoran data dan metrik model `v3`. |
| `GET /api/news` | Mengecek status jendela *blackout* berita dan jadwal event penting terdekat. |
| `POST /api/news/analyze` | Menganalisis sentimen teks berita (LLM opsional atau leksikal lokal). |
| `GET /api/academic/info` & `POST /api/academic/predict` | Info metrik, peta modul RPL3504, dan prediksi model original **JB16**. |
| `GET/POST /api/journal`, `PATCH/DELETE /api/journal/{id}` | CRUD Jurnal Paper Trading berbasis SQLite lokal (`data/paper_journal.db`). |
| `GET /api/journal/export/csv` & `/api/journal/export/pdf` | Mengunduh seluruh catatan Jurnal Paper Trading dalam format CSV atau PDF. |

---

## Struktur Direktori

```text
eurusd-web/
├── app/
│   ├── main.py              # Entry point FastAPI & seluruh rute halaman/API
│   ├── data_pipeline.py     # Unduh & cache 1h, re-agregasi H4/D1, audit kebocoran
│   ├── features.py          # Rekayasa fitur teknikal causal & stasioner (v3)
│   ├── risk.py              # Sinyal 3-zona & kalkulator lot/SL/TP berbasis ATR
│   ├── backtest.py          # Engine walk-forward backtest (Gross vs Net)
│   ├── news_filter.py       # Kalender blackout berita & analisis sentimen AI/lokal
│   ├── journal.py           # Penyimpanan SQLite & ekspor CSV/PDF Jurnal Paper Trading
│   ├── academic.py          # Pelestarian model original JB16 & peta modul RPL3504
│   └── static/              # Frontend HTML, CSS, dan JS (index, trading, backtest, akademik, berita)
├── data/                    # Cache CSV 1h/H4/D1, dataset JB16, jadwal event, & paper_journal.db
├── models/
│   ├── academic_jb16/       # Artifak & metrik model original tugas kuliah JB16
│   ├── model_v3_h4.joblib   # Model trading v3 timeframe H4
│   ├── model_v3_d1.joblib   # Model trading v3 timeframe D1
│   └── metrics_v3.json      # Metrik jujur & hasil audit kebocoran data v3
├── tests/
│   ├── test_app.py          # Pengujian endpoint web & akademik
│   └── test_trading.py      # Pengujian fitur, risiko, backtest, berita, & jurnal
├── train_v3.py              # Skrip pelatihan ulang model v3 (H4 & D1)
├── requirements.txt         # Daftar dependensi Python
├── .env.example             # Template konfigurasi opsional API key & MT5
└── README.md                # Dokumentasi proyek
```
