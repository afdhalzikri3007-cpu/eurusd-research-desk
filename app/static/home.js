/**
 * home.js — Memuat ringkasan beranda (health v3, candle H4/D1 terbaru, dan status berita).
 */
(function () {
  const { el, renderNavbar, fmtNum, fmtPct } = window.FXUI;
  renderNavbar("/");

  async function init() {
    const cardsHost = document.getElementById("summary-cards");
    const tbody = document.getElementById("latest-table-body");
    const newsBox = document.getElementById("home-news-box");

    try {
      const [healthRes, h4Res, d1Res, newsRes] = await Promise.all([
        fetch("/api/health"),
        fetch("/api/latest?tf=H4"),
        fetch("/api/latest?tf=D1"),
        fetch("/api/news"),
      ]);
      const health = await healthRes.json();
      const h4 = h4Res.ok ? await h4Res.json() : null;
      const d1 = d1Res.ok ? await d1Res.json() : null;
      const news = newsRes.ok ? await newsRes.json() : null;

      const auditH4 = health.leakage_audit?.v3_h4 || {};
      const auditLegacy = health.leakage_audit?.legacy_daily || {};
      const mH4 = health.metrics_summary?.H4 || {};
      const mD1 = health.metrics_summary?.D1 || {};

      cardsHost.textContent = "";
      const cards = [
        {
          label: "Feed 1h -> H4 (v3)",
          val: auditH4.leakage_detected === false ? "Bersih (0% Leak)" : "Perlu Cek",
          note: `Close==Open: ${auditH4.close_eq_open_pct ?? "-"}% (vs Lama ${auditLegacy.close_eq_open_pct ?? "-"}%)`,
        },
        {
          label: "Akurasi Jujur Out-of-Sample",
          val: `H4 ${fmtPct((mH4.accuracy || 0) * 100, 1)} · D1 ${fmtPct((mD1.accuracy || 0) * 100, 1)}`,
          note: `Baseline mayoritas H4 ${fmtPct((mH4.majority_baseline || 0) * 100, 1)} · D1 ${fmtPct((mD1.majority_baseline || 0) * 100, 1)}`,
        },
        {
          label: "Default Manajemen Risiko",
          val: `$${health.default_risk?.balance ?? 1000} · ${health.default_risk?.risk_pct ?? 1}%`,
          note: `Spread ${health.default_risk?.spread_pips ?? 1.2} pips · Slippage ${health.default_risk?.slippage_pips ?? 0.2} pips`,
        },
        {
          label: "Filter Berita Hari Ini",
          val: news?.is_blackout ? "NO-TRADE (Blackout)" : "Aman Terbuka",
          note: news?.reason || "-",
        },
      ];
      cards.forEach((c) => {
        cardsHost.appendChild(el("div", { class: "stat-card" }, [
          el("div", { class: "stat-label", text: c.label }),
          el("div", { class: "stat-value", text: c.val }),
          el("div", { class: "stat-note", text: c.note }),
        ]));
      });

      tbody.textContent = "";
      [
        { tf: "H4 (4-Jam)", bar: h4, m: mH4 },
        { tf: "D1 (Harian)", bar: d1, m: mD1 },
      ].forEach(({ tf, bar, m }) => {
        if (!bar) return;
        tbody.appendChild(el("tr", {}, [
          el("td", {}, el("strong", { text: tf })),
          el("td", { class: "num", text: bar.timestamp }),
          el("td", { class: "num", text: fmtNum(bar.open, 5) }),
          el("td", { class: "num", text: fmtNum(bar.high, 5) }),
          el("td", { class: "num", text: fmtNum(bar.low, 5) }),
          el("td", { class: "num", text: fmtNum(bar.close, 5) }),
          el("td", { class: "num", text: `${bar.atr_pips} pips` }),
          el("td", { class: "num", text: `${bar.rsi_14}` }),
          el("td", { text: m.winner || "-" }),
        ]));
      });

      newsBox.textContent = "";
      if (news) {
        newsBox.appendChild(el("div", {
          class: `alert ${news.is_blackout ? "alert-danger" : "alert-success"}`,
          text: `${news.reason} (Referensi UTC: ${news.reference_utc})`,
        }));
        if (news.upcoming_events && news.upcoming_events.length) {
          const nextEv = news.upcoming_events[0];
          newsBox.appendChild(el("p", {
            class: "muted",
            text: `Jadwal besar terdekat: ${nextEv.title} (${nextEv.currency}) pada ${nextEv.timestamp_utc}.`,
          }));
        }
      }
    } catch (err) {
      cardsHost.textContent = "Gagal memuat ringkasan beranda.";
    }
  }

  init();
})();
