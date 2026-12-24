/**
 * trading.js — Logika Workstation Sinyal H4/D1, Kalkulator Lot/SL/TP, dan Jurnal Paper Trading.
 */
(function () {
  const { el, renderNavbar, fmtNum, fmtUsd, fmtPct, renderCandleChart, toast, setBusy, flashEl } = window.FXUI;
  renderNavbar("/trading");

  const JOURNAL_KEY = "fx_paper_journal_v3";
  let currentTf = "H4";
  let recentBars = [];
  let lastAnalysis = null;

  const form = document.getElementById("trade-form");
  const statusEl = document.getElementById("feed-status");
  const resultArea = document.getElementById("result-area");
  const candleSvg = document.getElementById("candle-svg");

  function setTimeframe(tf) {
    currentTf = tf;
    document.getElementById("tf-h4").classList.toggle("active", tf === "H4");
    document.getElementById("tf-d1").classList.toggle("active", tf === "D1");
    document.getElementById("tf-badge").textContent = `Timeframe ${tf}`;
  }

  function clearErrors() {
    document.querySelectorAll("[data-err]").forEach((n) => (n.textContent = ""));
  }

  function showErrors(errors) {
    Object.entries(errors || {}).forEach(([k, msg]) => {
      const target = document.querySelector(`[data-err="${k}"]`);
      if (target) target.textContent = msg;
    });
  }

  function getPayload() {
    return {
      timeframe: currentTf,
      timestamp: document.getElementById("timestamp").value,
      open: document.getElementById("open").value,
      high: document.getElementById("high").value,
      low: document.getElementById("low").value,
      close: document.getElementById("close").value,
      balance: document.getElementById("balance").value,
      risk_pct: document.getElementById("risk_pct").value,
      threshold: document.getElementById("threshold").value,
      sl_atr_mult: document.getElementById("sl_atr_mult").value,
      tp_atr_mult: document.getElementById("tp_atr_mult").value,
      spread_pips: document.getElementById("spread_pips").value,
      commission_per_lot: document.getElementById("commission_per_lot").value,
      slippage_pips: document.getElementById("slippage_pips").value,
      use_news_filter: document.getElementById("use_news_filter").checked,
    };
  }

  async function loadLatest(refresh = false, triggerBtn = null) {
    setBusy(triggerBtn, true, refresh ? "Mengunduh..." : "Memuat...");
    statusEl.textContent = refresh
      ? `Mengunduh data 1h terbaru untuk ${currentTf}...`
      : `Memuat candle ${currentTf} terbaru...`;
    try {
      const res = await fetch(`/api/latest?tf=${currentTf}&refresh=${refresh}`);
      const data = await res.json();
      if (!res.ok) {
        statusEl.textContent = data.error || "Gagal mengambil data terbaru.";
        toast(statusEl.textContent, "danger");
        return;
      }
      document.getElementById("timestamp").value = data.timestamp;
      document.getElementById("open").value = data.open;
      document.getElementById("high").value = data.high;
      document.getElementById("low").value = data.low;
      document.getElementById("close").value = data.close;
      recentBars = data.recent_bars || [];
      document.getElementById("chart-meta").textContent =
        `${data.timeframe} · ${data.total_bars} bar bersih · ATR(14): ${data.atr_pips} pips · RSI(14): ${data.rsi_14}`;
      statusEl.textContent = `${data.note} (${data.timestamp})`;
      await runPredict(null, Boolean(triggerBtn));
      if (triggerBtn) toast(`Data ${currentTf} terbaru dimuat.`, "success");
    } catch (err) {
      statusEl.textContent = "Terjadi gangguan koneksi ke server.";
      toast("Gagal terhubung ke server.", "danger");
    } finally {
      setBusy(triggerBtn, false);
    }
  }

  async function runPredict(triggerBtn = null, userTriggered = false) {
    clearErrors();
    setBusy(triggerBtn, true, "Menganalisis...");
    try {
      const res = await fetch("/api/predict", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(getPayload()),
      });
      const data = await res.json();
      if (res.status === 422) {
        showErrors(data.errors || {});
        toast("Periksa input yang ditandai merah.", "warning");
        return;
      }
      if (!res.ok) {
        resultArea.textContent = "";
        resultArea.appendChild(el("div", { class: "alert alert-danger", text: data.error || "Gagal menganalisis sinyal." }));
        toast(data.error || "Gagal menganalisis sinyal.", "danger");
        return;
      }
      lastAnalysis = data;
      renderResult(data);
      renderCandleChart(candleSvg, recentBars, {
        entry: data.trade_plan.entry,
        stop_loss: data.trade_plan.stop_loss,
        take_profit: data.trade_plan.take_profit,
      });
      if (userTriggered || triggerBtn) {
        flashEl(resultArea, true);
        toast(`Sinyal ${data.timeframe}: ${data.signal.decision} (P Naik ${(data.signal.p_up * 100).toFixed(1)}%)`, "success");
      }
    } finally {
      setBusy(triggerBtn, false);
    }
  }

  function renderResult(d) {
    resultArea.textContent = "";
    const sig = d.signal;
    const plan = d.trade_plan;
    const ind = d.indicators;

    const banner = el("div", { class: `signal-banner ${sig.decision}` }, [
      el("div", { style: "display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;" }, [
        el("div", {}, [
          el("div", { class: "muted", text: `Keputusan 3-Zona (${d.timeframe} · ${d.winner_model})` }),
          el("div", { class: "signal-title", text: sig.decision }),
        ]),
        el("button", {
          type: "button",
          class: "btn-dark btn-sm",
          text: "Catat ke Jurnal Paper Trading",
          onclick: async (e) => {
            const btn = e.currentTarget;
            try {
              setBusy(btn, true, "Menyimpan...");
              await addJournalEntry(d);
              btn.textContent = "Tercatat ✓";
              setTimeout(() => { btn.textContent = "Catat ke Jurnal Paper Trading"; }, 1800);
              toast(`Sinyal ${d.signal.decision} (${d.timeframe}) disimpan ke SQLite Jurnal Paper Trading.`, "success");
              const jPanel = document.getElementById("journal-body")?.closest(".panel");
              flashEl(jPanel, true);
            } catch (err) {
              toast(`Gagal menyimpan jurnal: ${err.message}`, "error");
            } finally {
              btn.disabled = false;
            }
          },
        }),
      ]),
      el("div", { class: "prob-bar-wrap" }, [
        el("div", { class: "prob-bar-up", style: `width:${(sig.p_up * 100).toFixed(1)}%` }),
        el("div", { class: "prob-bar-down", style: `width:${(sig.p_down * 100).toFixed(1)}%` }),
      ]),
      el("div", {
        style: "display:flex;justify-content:space-between;font-size:0.86rem;font-weight:600;",
      }, [
        el("span", { text: `P(Naik): ${fmtPct(sig.p_up * 100, 1)}` }),
        el("span", { text: `Ambang: ${fmtPct(sig.threshold * 100, 1)}` }),
        el("span", { text: `P(Turun): ${fmtPct(sig.p_down * 100, 1)}` }),
      ]),
      el("ul", { style: "margin:8px 0 0;padding-left:18px;font-size:0.88rem;" },
        (sig.reasons || []).map((r) => el("li", { text: r }))
      ),
    ]);
    resultArea.appendChild(banner);

    if (plan.warnings && plan.warnings.length) {
      plan.warnings.forEach((w) => {
        resultArea.appendChild(el("div", { class: "alert alert-warning", text: w }));
      });
    }

    const planPanel = el("div", { class: "panel" }, [
      el("h2", {
        text: sig.decision === "NO-TRADE"
          ? `Rencana Referensi (${plan.levels_side}) — Status Saat Ini NO-TRADE`
          : `Rencana Posisi ${plan.levels_side} Berbasis ATR`,
      }),
      el("div", { class: "grid-4" }, [
        stat("Harga Entry", fmtNum(plan.entry, 5), `Close bar ${d.timeframe}`),
        stat("Stop Loss", fmtNum(plan.stop_loss, 5), `Jarak ${plan.sl_pips} pips`),
        stat("Take Profit", fmtNum(plan.take_profit, 5), `Jarak ${plan.tp_pips} pips`),
        stat("Risk : Reward", `1 : ${plan.rr_ratio}`, `ATR(14): ${ind.atr_pips} pips`),
        stat("Ukuran Lot", `${plan.lot_size.toFixed(2)} lot`, `Raw lot: ${plan.raw_lot}`),
        stat("Risiko Aktual", fmtUsd(plan.actual_risk_usd), `Batas ${plan.risk_pct}% (${fmtUsd(plan.max_risk_usd)})`),
        stat("Est. Biaya Broker", fmtUsd(plan.estimated_cost_usd), "Spread + komisi + slippage"),
        stat("Net Profit @ TP", fmtUsd(plan.net_tp_usd), `Gross ${fmtUsd(plan.potential_profit_usd)}`),
      ]),
    ]);
    resultArea.appendChild(planPanel);

    const factorsPanel = el("div", { class: "panel" }, [
      el("h2", { text: "Faktor Penggerak Model & Indikator Konteks" }),
      el("p", {
        class: "muted",
        text: `Proyeksi return bar berikutnya: ${d.pred_return_pct >= 0 ? "+" : ""}${d.pred_return_pct}% (Close perkiraan ${fmtNum(d.pred_next_close, 5)}). Histori konteks: ${ind.history_bars_used} bar berurutan.`,
      }),
      el("table", {}, [
        el("thead", {}, el("tr", {}, [
          el("th", { text: "Fitur Causal" }),
          el("th", { text: "Arah Pengaruh" }),
          el("th", { class: "num", text: "Kontribusi" }),
        ])),
        el("tbody", {}, (d.top_factors || []).map((f) =>
          el("tr", {}, [
            el("td", { text: f.feature }),
            el("td", { text: f.effect }),
            el("td", { class: "num", text: String(f.contribution) }),
          ])
        )),
      ]),
    ]);
    resultArea.appendChild(factorsPanel);
  }

  function stat(label, value, note) {
    return el("div", { class: "stat-card" }, [
      el("div", { class: "stat-label", text: label }),
      el("div", { class: "stat-value", text: value }),
      el("div", { class: "stat-note", text: note }),
    ]);
  }

  // ======================== JURNAL PAPER TRADING (SQLITE) ========================
  let journalCache = [];

  async function migrateLocalJournalIfNeeded(currentItems) {
    let legacy = [];
    try {
      legacy = JSON.parse(localStorage.getItem(JOURNAL_KEY) || "[]");
    } catch {
      legacy = [];
    }
    if (!Array.isArray(legacy) || !legacy.length) return false;
    if (currentItems.length > 0) {
      localStorage.removeItem(JOURNAL_KEY);
      return false;
    }
    for (const row of legacy.slice().reverse()) {
      await fetch("/api/journal", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          timestamp: row.timestamp,
          timeframe: row.timeframe,
          decision: row.decision,
          p_up: row.p_up,
          entry: row.entry,
          sl: row.sl,
          tp: row.tp,
          lot: row.lot,
          rr: row.rr,
          status: row.status,
        }),
      });
    }
    localStorage.removeItem(JOURNAL_KEY);
    return true;
  }

  async function addJournalEntry(d) {
    const res = await fetch("/api/journal", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        timestamp: d.timestamp,
        timeframe: d.timeframe,
        decision: d.signal.decision,
        p_up: d.signal.p_up,
        entry: d.trade_plan.entry,
        sl: d.trade_plan.stop_loss,
        tp: d.trade_plan.take_profit,
        lot: d.trade_plan.lot_size,
        rr: d.trade_plan.rr_ratio,
        status: d.signal.decision === "NO-TRADE" ? "SKIP" : "OPEN",
      }),
    });
    const payload = await res.json();
    if (!res.ok) throw new Error(payload.error || "Gagal menyimpan ke SQLite.");
    await renderJournal();
  }

  async function renderJournal() {
    const body = document.getElementById("journal-body");
    const statsEl = document.getElementById("journal-stats");
    try {
      const res = await fetch("/api/journal");
      let data = await res.json();
      if (await migrateLocalJournalIfNeeded(data.items || [])) {
        const res2 = await fetch("/api/journal");
        data = await res2.json();
      }
      const items = data.items || [];
      const stats = data.stats || { total: 0, closed: 0, win_rate: 0, total_r: 0 };
      journalCache = items;

      body.textContent = "";
      statsEl.textContent = "";

      statsEl.appendChild(el("span", { class: "badge", text: `Total Catatan: ${stats.total}` }));
      statsEl.appendChild(el("span", { class: "badge", text: `Selesai (WIN/LOSS): ${stats.closed}` }));
      statsEl.appendChild(el("span", {
        class: "badge badge-buy",
        text: `Win Rate Demo: ${Number(stats.win_rate || 0).toFixed(1)}%`,
      }));
      const totalR = Number(stats.total_r || 0);
      statsEl.appendChild(el("span", {
        class: `badge ${totalR >= 0 ? "badge-buy" : "badge-sell"}`,
        text: `Akumulasi R: ${totalR >= 0 ? "+" : ""}${totalR.toFixed(2)}R`,
      }));

      if (!items.length) {
        body.appendChild(el("tr", {}, el("td", { colspan: "9", class: "muted", text: "Belum ada catatan paper trading. Klik 'Catat ke Jurnal Paper Trading' di atas." })));
        return;
      }

      items.forEach((item) => {
        const sel = el("select", {
          onchange: async (e) => {
            const newStatus = e.target.value;
            const patchRes = await fetch(`/api/journal/${item.id}`, {
              method: "PATCH",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ status: newStatus }),
            });
            if (patchRes.ok) {
              toast(`Status jurnal #${item.id} diubah ke ${newStatus}.`, "info");
              await renderJournal();
            } else {
              toast("Gagal memperbarui status jurnal.", "error");
            }
          },
        }, ["OPEN", "WIN", "LOSS", "SKIP"].map((opt) => {
          const o = el("option", { value: opt, text: opt });
          if (item.status === opt) o.selected = true;
          return o;
        }));

        body.appendChild(el("tr", {}, [
          el("td", { class: "num", text: item.timestamp }),
          el("td", { text: item.timeframe }),
          el("td", {}, el("span", {
            class: `badge ${item.decision === "BUY" ? "badge-buy" : item.decision === "SELL" ? "badge-sell" : "badge-neutral"}`,
            text: item.decision,
          })),
          el("td", { class: "num", text: fmtPct(item.p_up * 100, 1) }),
          el("td", { class: "num", text: fmtNum(item.entry, 5) }),
          el("td", { class: "num", text: fmtNum(item.sl, 5) }),
          el("td", { class: "num", text: fmtNum(item.tp, 5) }),
          el("td", { class: "num", text: Number(item.lot).toFixed(2) }),
          el("td", {}, sel),
        ]));
      });
    } catch (err) {
      body.textContent = "";
      body.appendChild(el("tr", {}, el("td", { colspan: "9", class: "muted", text: `Gagal memuat jurnal SQLite: ${err.message}` })));
    }
  }

  document.getElementById("tf-h4").addEventListener("click", () => { setTimeframe("H4"); loadLatest(false, document.getElementById("tf-h4")); });
  document.getElementById("tf-d1").addEventListener("click", () => { setTimeframe("D1"); loadLatest(false, document.getElementById("tf-d1")); });
  document.getElementById("btn-load-latest").addEventListener("click", (e) => loadLatest(false, e.currentTarget));
  document.getElementById("btn-refresh-online").addEventListener("click", (e) => loadLatest(true, e.currentTarget));

  document.getElementById("preset-std").addEventListener("click", () => {
    document.getElementById("spread_pips").value = "1.2";
    document.getElementById("commission_per_lot").value = "0";
    document.getElementById("slippage_pips").value = "0.2";
    toast("Preset Standard (1.2 pips) diterapkan.", "info");
    if (lastAnalysis) runPredict(null, true);
  });

  document.getElementById("preset-ecn").addEventListener("click", () => {
    document.getElementById("spread_pips").value = "0.2";
    document.getElementById("commission_per_lot").value = "7";
    document.getElementById("slippage_pips").value = "0.2";
    toast("Preset Raw/ECN (0.2 pips + $7) diterapkan.", "info");
    if (lastAnalysis) runPredict(null, true);
  });

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    runPredict(document.getElementById("btn-analyze"), true);
  });

  document.getElementById("btn-export-journal").addEventListener("click", () => {
    if (!journalCache.length) {
      toast("Jurnal masih kosong.", "warning");
      return;
    }
    window.location.href = "/api/journal/export/csv";
    toast("Mengunduh jurnal (CSV)...", "success");
  });

  document.getElementById("btn-export-pdf").addEventListener("click", () => {
    if (!journalCache.length) {
      toast("Jurnal masih kosong.", "warning");
      return;
    }
    window.location.href = "/api/journal/export/pdf";
    toast("Mengunduh laporan jurnal (PDF)...", "success");
  });

  document.getElementById("btn-clear-journal").addEventListener("click", async () => {
    await fetch("/api/journal", { method: "DELETE" });
    localStorage.removeItem(JOURNAL_KEY);
    await renderJournal();
    toast("Jurnal paper trading di SQLite dikosongkan.", "info");
  });

  renderJournal();
  loadLatest(false);
})();
