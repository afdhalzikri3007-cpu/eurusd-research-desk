/**
 * backtest.js — Mengelola Backtest Out-of-Sample & Audit Kebocoran Data v3.
 */
(function () {
  const { el, renderNavbar, fmtNum, fmtUsd, fmtPct, renderEquityChart, toast, setBusy, flashEl } = window.FXUI;
  renderNavbar("/backtest");

  let currentTf = "H4";

  function setTf(tf) {
    currentTf = tf;
    document.getElementById("bt-h4").classList.toggle("active", tf === "H4");
    document.getElementById("bt-d1").classList.toggle("active", tf === "D1");
  }

  async function runBacktest(triggerBtn = null, userTriggered = false) {
    setBusy(triggerBtn, true, "Menghitung...");
    try {
      const params = new URLSearchParams({
        tf: currentTf,
        balance: document.getElementById("bt_balance").value,
        risk_pct: document.getElementById("bt_risk").value,
        spread_pips: document.getElementById("bt_spread").value,
        commission_per_lot: document.getElementById("bt_comm").value,
        slippage_pips: document.getElementById("bt_slip").value,
        threshold: document.getElementById("bt_thr").value,
        sl_atr_mult: document.getElementById("bt_sl").value,
        tp_atr_mult: document.getElementById("bt_tp").value,
        use_news_filter: "true",
      });

      const res = await fetch(`/api/backtest?${params.toString()}`);
      const d = await res.json();
      if (!res.ok) {
        document.getElementById("bt-cards").textContent = d.error || "Gagal menjalankan backtest.";
        toast(d.error || "Gagal menjalankan backtest.", "danger");
        return;
      }

      const g = d.gross_metrics;
      const n = d.net_metrics;
      const s = d.summary;

      document.getElementById("bt-period").textContent =
        `Periode Uji ${d.timeframe}: ${d.test_period} (${d.bars_evaluated} bar · ${s.skipped_neutral} NO-TRADE netral · ${s.skipped_blackout} blackout)`;

      const cards = document.getElementById("bt-cards");
      cards.textContent = "";
      [
        { label: "Ekuitas Akhir (Net)", val: fmtUsd(n.final_equity), note: `Return ${fmtPct(n.return_pct)} (Gross ${fmtUsd(g.final_equity)})` },
        { label: "Net Profit vs Biaya Broker", val: fmtUsd(n.net_profit), note: `Gross ${fmtUsd(g.net_profit)} − Biaya ${fmtUsd(s.total_broker_cost_usd)}` },
        { label: "Win Rate & Profit Factor", val: `${fmtPct(n.win_rate_pct, 1)} · PF ${n.profit_factor}`, note: `Expectancy ${n.expectancy_r >= 0 ? "+" : ""}${n.expectancy_r}R · ${s.total_trades} trades` },
        { label: "Max Drawdown (Net)", val: fmtPct(n.max_drawdown_pct), note: `Sharpe est. ${n.sharpe_estimate} (Gross DD ${fmtPct(g.max_drawdown_pct)})` },
      ].forEach((c) => {
        cards.appendChild(el("div", { class: "stat-card" }, [
          el("div", { class: "stat-label", text: c.label }),
          el("div", { class: "stat-value", text: c.val }),
          el("div", { class: "stat-note", text: c.note }),
        ]));
      });

      renderEquityChart(document.getElementById("equity-svg"), d.equity_curve);
      if (userTriggered || triggerBtn) {
        flashEl(cards, true);
        toast(`Backtest ${d.timeframe} selesai: Net ${fmtUsd(n.net_profit)} (${s.total_trades} transaksi).`, "success");
      }

    const tbody = document.getElementById("bt-trades-body");
    tbody.textContent = "";
    if (!d.trades || !d.trades.length) {
      tbody.appendChild(el("tr", {}, el("td", { colspan: "11", class: "muted", text: "Tidak ada transaksi yang lolos filter ambang probabilitas ini." })));
    } else {
      d.trades.forEach((t) => {
        tbody.appendChild(el("tr", {}, [
          el("td", { class: "num", text: t.entry_time }),
          el("td", { class: "num", text: t.exit_time }),
          el("td", {}, el("span", { class: `badge ${t.side === "BUY" ? "badge-buy" : "badge-sell"}`, text: t.side })),
          el("td", { class: "num", text: Number(t.lot).toFixed(2) }),
          el("td", { class: "num", text: fmtNum(t.entry, 5) }),
          el("td", { class: "num", text: fmtNum(t.exit, 5) }),
          el("td", { text: t.exit_reason }),
          el("td", { class: "num", text: fmtUsd(t.gross_usd) }),
          el("td", { class: "num", text: fmtUsd(t.cost_usd) }),
          el("td", { class: "num", text: fmtUsd(t.net_usd) }),
          el("td", { class: "num", text: `${t.r_multiple >= 0 ? "+" : ""}${t.r_multiple}R` }),
        ]));
      });
    }
    } finally {
      setBusy(triggerBtn, false);
    }
  }

  async function loadAudit() {
    const res = await fetch("/api/audit");
    const a = await res.json();
    const host = document.getElementById("audit-tables");
    host.textContent = "";

    const rows = [a.leakage_audit?.legacy_daily, a.leakage_audit?.v3_h4, a.leakage_audit?.v3_d1].filter(Boolean);
    host.appendChild(el("div", { class: "table-scroll" }, el("table", {}, [
      el("thead", {}, el("tr", {}, [
        el("th", { text: "Dataset" }),
        el("th", { class: "num", text: "Baris" }),
        el("th", { class: "num", text: "Close == Open" }),
        el("th", { class: "num", text: "Aturan Midpoint" }),
        el("th", { class: "num", text: "Korelasi Mid->Next" }),
        el("th", { text: "Status Kejujuran" }),
      ])),
      el("tbody", {}, rows.map((r) => el("tr", {}, [
        el("td", { text: r.name }),
        el("td", { class: "num", text: String(r.rows) }),
        el("td", { class: "num", text: `${r.close_eq_open_pct}%` }),
        el("td", { class: "num", text: `${(r.trivial_rule_acc * 100).toFixed(2)}%` }),
        el("td", { class: "num", text: String(r.mid_next_corr) }),
        el("td", {}, el("span", {
          class: `badge ${r.leakage_detected ? "badge-sell" : "badge-buy"}`,
          text: r.leakage_detected ? "Bocor" : "Bersih",
        })),
      ]))),
    ])));

    ["H4", "D1"].forEach((tf) => {
      const info = a.timeframes?.[tf];
      if (!info) return;
      host.appendChild(el("h3", { text: `Kandidat Model TimeSeriesSplit CV (${tf}) — Pemenang: ${info.winner_model}` }));
      host.appendChild(el("div", { class: "table-scroll" }, el("table", {}, [
        el("thead", {}, el("tr", {}, [
          el("th", { text: "Model Kandidat" }),
          el("th", { class: "num", text: "CV ROC-AUC" }),
          el("th", { class: "num", text: "CV Accuracy" }),
          el("th", { class: "num", text: "CV Log Loss" }),
        ])),
        el("tbody", {}, (info.candidates || []).map((c) => el("tr", {}, [
          el("td", { text: c.name }),
          el("td", { class: "num", text: String(c.cv_roc_auc) }),
          el("td", { class: "num", text: `${(c.cv_accuracy * 100).toFixed(2)}%` }),
          el("td", { class: "num", text: String(c.cv_log_loss) }),
        ]))),
      ])));

      host.appendChild(el("p", {
        class: "muted",
        text: `Test Set (${info.test_rows} bar, ${info.test_range}): Accuracy ${(info.test_metrics.accuracy * 100).toFixed(2)}% (Baseline ${(info.test_metrics.majority_baseline * 100).toFixed(2)}%), ROC-AUC ${info.test_metrics.roc_auc}, Implied Close MAE ${info.test_metrics.implied_close_mae} (Random Walk ${info.test_metrics.random_walk_close_mae}).`,
      }));
    });
  }

  document.getElementById("bt-h4").addEventListener("click", (e) => { setTf("H4"); runBacktest(e.currentTarget, true); });
  document.getElementById("bt-d1").addEventListener("click", (e) => { setTf("D1"); runBacktest(e.currentTarget, true); });
  document.getElementById("bt-preset-std").addEventListener("click", (e) => {
    document.getElementById("bt_spread").value = "1.2";
    document.getElementById("bt_comm").value = "0";
    document.getElementById("bt_slip").value = "0.2";
    runBacktest(e.currentTarget, true);
  });
  document.getElementById("bt-preset-ecn").addEventListener("click", (e) => {
    document.getElementById("bt_spread").value = "0.2";
    document.getElementById("bt_comm").value = "7";
    document.getElementById("bt_slip").value = "0.2";
    runBacktest(e.currentTarget, true);
  });
  document.getElementById("bt-preset-zero").addEventListener("click", (e) => {
    document.getElementById("bt_spread").value = "0";
    document.getElementById("bt_comm").value = "0";
    document.getElementById("bt_slip").value = "0";
    runBacktest(e.currentTarget, true);
  });
  document.getElementById("bt-form").addEventListener("submit", (e) => {
    e.preventDefault();
    runBacktest(e.currentTarget.querySelector('button[type="submit"]'), true);
  });

  runBacktest();
  loadAudit();
})();
