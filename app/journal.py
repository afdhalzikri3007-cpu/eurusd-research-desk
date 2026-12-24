"""
journal.py — Penyimpanan SQLite lokal serta ekspor CSV dan PDF untuk Jurnal Paper Trading EUR/USD.
"""
from __future__ import annotations

import csv
import io
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from fpdf import FPDF

from app.data_pipeline import ROOT

DEFAULT_JOURNAL_DB = ROOT / "data" / "paper_journal.db"
VALID_STATUSES = {"OPEN", "WIN", "LOSS", "SKIP"}
VALID_DECISIONS = {"BUY", "SELL", "NO-TRADE"}


def _connect(db_path: Path | None = None) -> sqlite3.Connection:
    target = Path(db_path) if db_path else DEFAULT_JOURNAL_DB
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target))
    conn.row_factory = sqlite3.Row
    return conn


def init_journal_db(db_path: Path | None = None) -> None:
    """Membuat tabel paper_journal jika belum ada."""
    with _connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS paper_journal (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                timeframe TEXT NOT NULL,
                decision TEXT NOT NULL,
                p_up REAL NOT NULL,
                entry REAL NOT NULL,
                sl REAL NOT NULL,
                tp REAL NOT NULL,
                lot REAL NOT NULL,
                rr REAL NOT NULL,
                status TEXT NOT NULL DEFAULT 'OPEN',
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def _compute_stats(items: list[dict]) -> dict:
    closed = [x for x in items if x["status"] in {"WIN", "LOSS"}]
    wins = sum(1 for x in closed if x["status"] == "WIN")
    total_r = sum(float(x["rr"] or 1.5) if x["status"] == "WIN" else -1.0 for x in closed)
    return {
        "total": len(items),
        "closed": len(closed),
        "wins": wins,
        "losses": len(closed) - wins,
        "win_rate": round((wins / len(closed)) * 100.0, 1) if closed else 0.0,
        "total_r": round(total_r, 2),
    }


def list_journal_entries(db_path: Path | None = None) -> dict:
    """Mengambil seluruh catatan jurnal paper trading beserta ringkasan performa."""
    init_journal_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, timestamp, timeframe, decision, p_up, entry, sl, tp, lot, rr, status, created_at
            FROM paper_journal
            ORDER BY id DESC
            """
        ).fetchall()
    items = [dict(r) for r in rows]
    return {"items": items, "stats": _compute_stats(items)}


def add_journal_entry(data: dict, db_path: Path | None = None) -> dict:
    """Menambahkan satu catatan sinyal ke SQLite."""
    init_journal_db(db_path)
    timestamp = str(data.get("timestamp", "")).strip()
    timeframe = str(data.get("timeframe", "H4")).upper().strip()
    decision = str(data.get("decision", "NO-TRADE")).upper().strip()
    if not timestamp:
        raise ValueError("Timestamp wajib diisi.")
    if timeframe not in {"H4", "D1"}:
        raise ValueError("Timeframe harus H4 atau D1.")
    if decision not in VALID_DECISIONS:
        raise ValueError("Decision harus BUY, SELL, atau NO-TRADE.")

    p_up = float(data["p_up"])
    entry = float(data["entry"])
    sl = float(data["sl"])
    tp = float(data["tp"])
    lot = float(data["lot"])
    rr = float(data.get("rr", 1.5))

    default_status = "SKIP" if decision == "NO-TRADE" else "OPEN"
    status = str(data.get("status", default_status)).upper().strip()
    if status not in VALID_STATUSES:
        raise ValueError("Status tidak valid.")

    created_at = datetime.now(timezone.utc).isoformat()
    with _connect(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO paper_journal (timestamp, timeframe, decision, p_up, entry, sl, tp, lot, rr, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (timestamp, timeframe, decision, p_up, entry, sl, tp, lot, rr, status, created_at),
        )
        conn.commit()
        new_id = cur.lastrowid
        row = conn.execute(
            "SELECT id, timestamp, timeframe, decision, p_up, entry, sl, tp, lot, rr, status, created_at FROM paper_journal WHERE id = ?",
            (new_id,),
        ).fetchone()
    return dict(row)


def update_journal_status(entry_id: int, status: str, db_path: Path | None = None) -> dict | None:
    """Memperbarui status hasil demo (OPEN/WIN/LOSS/SKIP) untuk satu catatan."""
    init_journal_db(db_path)
    clean_status = str(status).upper().strip()
    if clean_status not in VALID_STATUSES:
        raise ValueError("Status harus OPEN, WIN, LOSS, atau SKIP.")
    with _connect(db_path) as conn:
        cur = conn.execute(
            "UPDATE paper_journal SET status = ? WHERE id = ?",
            (clean_status, entry_id),
        )
        conn.commit()
        if cur.rowcount == 0:
            return None
        row = conn.execute(
            "SELECT id, timestamp, timeframe, decision, p_up, entry, sl, tp, lot, rr, status, created_at FROM paper_journal WHERE id = ?",
            (entry_id,),
        ).fetchone()
    return dict(row)


def delete_journal_entry(entry_id: int, db_path: Path | None = None) -> bool:
    """Menghapus satu baris catatan jurnal berdasarkan ID."""
    init_journal_db(db_path)
    with _connect(db_path) as conn:
        cur = conn.execute("DELETE FROM paper_journal WHERE id = ?", (entry_id,))
        conn.commit()
        return cur.rowcount > 0


def clear_journal_entries(db_path: Path | None = None) -> int:
    """Mengosongkan seluruh tabel jurnal paper trading."""
    init_journal_db(db_path)
    with _connect(db_path) as conn:
        cur = conn.execute("DELETE FROM paper_journal")
        conn.commit()
        return cur.rowcount


def export_journal_csv(db_path: Path | None = None) -> str:
    """Mengekspor seluruh jurnal ke string CSV UTF-8."""
    data = list_journal_entries(db_path)
    buf = io.StringIO()
    cols = ["id", "timestamp", "timeframe", "decision", "p_up", "entry", "sl", "tp", "lot", "rr", "status", "created_at"]
    writer = csv.DictWriter(buf, fieldnames=cols)
    writer.writeheader()
    for row in data["items"]:
        writer.writerow({k: row.get(k, "") for k in cols})
    return buf.getvalue()


def export_journal_pdf(db_path: Path | None = None) -> bytes:
    """Mengekspor laporan Jurnal Paper Trading EUR/USD menjadi file PDF (A4 Landscape)."""
    data = list_journal_entries(db_path)
    items = data["items"]
    stats = data["stats"]

    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=14)
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 15)
    pdf.cell(0, 9, "Laporan Jurnal Paper Trading EUR/USD Studio", new_x="LMARGIN", new_y="NEXT")

    pdf.set_font("Helvetica", "", 9.5)
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    pdf.set_text_color(90, 98, 110)
    pdf.cell(
        0,
        6,
        f"Dicetak: {generated} | Sumber: SQLite Lokal (data/paper_journal.db)",
        new_x="LMARGIN",
        new_y="NEXT",
    )

    pdf.ln(2)
    pdf.set_text_color(20, 24, 30)
    pdf.set_font("Helvetica", "B", 10)
    sign_r = "+" if stats["total_r"] >= 0 else ""
    summary = (
        f"Total Catatan: {stats['total']}   |   "
        f"Selesai (WIN/LOSS): {stats['closed']}   |   "
        f"Win Rate Demo: {stats['win_rate']:.1f}%   |   "
        f"Akumulasi R: {sign_r}{stats['total_r']:.2f}R"
    )
    pdf.set_fill_color(238, 244, 248)
    pdf.cell(0, 9, summary, border=1, fill=True, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)

    headers = [
        ("ID", 12, "C"),
        ("Waktu Candle (UTC)", 46, "L"),
        ("TF", 14, "C"),
        ("Sinyal", 24, "C"),
        ("P(Naik)", 20, "R"),
        ("Entry", 28, "R"),
        ("Stop Loss", 28, "R"),
        ("Take Profit", 28, "R"),
        ("Lot", 18, "R"),
        ("R:R", 18, "R"),
        ("Hasil", 22, "C"),
    ]

    pdf.set_font("Helvetica", "B", 9)
    pdf.set_fill_color(31, 41, 55)
    pdf.set_text_color(255, 255, 255)
    for title, width, align in headers:
        pdf.cell(width, 8, title, border=1, align=align, fill=True)
    pdf.ln()

    pdf.set_font("Helvetica", "", 8.8)
    pdf.set_text_color(20, 24, 30)
    if not items:
        total_w = sum(w for _, w, _ in headers)
        pdf.cell(total_w, 10, "Belum ada catatan paper trading tersimpan.", border=1, align="C")
        pdf.ln()
    else:
        for idx, row in enumerate(items):
            fill = idx % 2 == 1
            pdf.set_fill_color(246, 248, 250)
            vals = [
                str(row["id"]),
                str(row["timestamp"])[:19].replace("T", " "),
                str(row["timeframe"]),
                str(row["decision"]),
                f"{float(row['p_up']) * 100:.1f}%",
                f"{float(row['entry']):.5f}",
                f"{float(row['sl']):.5f}",
                f"{float(row['tp']):.5f}",
                f"{float(row['lot']):.2f}",
                f"1:{float(row['rr']):.2f}",
                str(row["status"]),
            ]
            for val, (_, width, align) in zip(vals, headers):
                pdf.cell(width, 7.5, val, border=1, align=align, fill=fill)
            pdf.ln()

    return bytes(pdf.output())
