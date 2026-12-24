/**
 * berita.js — Pengelola Kalender Blackout Berita EUR/USD & Analyzer Sentimen Makro.
 */
(function () {
  const { el, renderNavbar, toast, setBusy, flashEl } = window.FXUI;
  renderNavbar("/berita");

  async function loadNews(refTs = "") {
    const q = refTs ? `?reference_ts=${encodeURIComponent(refTs)}` : "";
    const res = await fetch(`/api/news${q}`);
    const d = await res.json();
    const banner = document.getElementById("news-status-banner");
    if (!res.ok) {
      banner.className = "alert alert-danger";
      banner.textContent = d.error || "Format tanggal tidak valid.";
      return;
    }

    banner.className = `alert ${d.is_blackout ? "alert-danger" : "alert-success"}`;
    banner.textContent = `${d.reason} (Referensi UTC: ${d.reference_utc})`;

    const allEvents = [
      ...(d.active_events || []),
      ...(d.upcoming_events || []),
      ...(d.recent_events || []),
    ];
    const body = document.getElementById("events-body");
    body.textContent = "";
    allEvents.forEach((ev) => {
      body.appendChild(el("tr", {}, [
        el("td", { class: "num nowrap", text: ev.timestamp_utc }),
        el("td", {}, el("strong", { text: ev.currency })),
        el("td", { text: ev.title }),
        el("td", { class: "num nowrap", text: `${ev.hours_from_ref >= 0 ? "+" : ""}${ev.hours_from_ref}j` }),
      ]));
    });
  }

  async function analyzeSentiment() {
    const host = document.getElementById("sentiment-result");
    const text = document.getElementById("news_text").value;
    const [provider, model] = document.getElementById("llm_provider").value.split(":");
    const apiKey = document.getElementById("llm_key").value;

    const res = await fetch("/api/news/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, provider, model: model || null, api_key: apiKey || null }),
    });
    const d = await res.json();
    host.textContent = "";
    if (!res.ok) {
      host.appendChild(el("div", { class: "alert alert-danger", text: d.error || "Gagal menganalisis teks." }));
      return;
    }

    const badgeClass = d.bias === "HAWKISH_EUR"
      ? "badge-buy"
      : (d.bias === "HAWKISH_USD" || d.bias === "HIGH_VOLATILITY_RISK")
        ? "badge-sell"
        : "badge-neutral";

    const modeInfo = d.model_used
      ? `Mode: ${d.mode} (${d.model_used}) · Keyakinan: ${d.confidence}`
      : `Mode: ${d.mode} · Keyakinan: ${d.confidence}`;

    const children = [
      el("div", { style: "display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;flex-wrap:wrap;" }, [
        el("span", { class: `badge ${badgeClass}`, text: d.bias }),
        el("span", { class: "muted", text: modeInfo }),
      ]),
      el("p", { style: "margin:0 0 8px;font-weight:600;", text: d.summary }),
      el("div", {
        class: `alert ${d.should_pause_trade ? "alert-warning" : "alert-info"}`,
        style: d.fallback_note ? "margin-bottom:8px;" : "margin-bottom:0;",
        text: d.should_pause_trade
          ? `Rekomendasi: Tahan entry sementara. ${d.caution}`
          : d.caution,
      }),
    ];

    if (d.fallback_note) {
      children.push(el("div", {
        class: "alert alert-warning",
        style: "margin-bottom:0;font-size:0.85rem;",
        text: d.fallback_note,
      }));
    }

    host.appendChild(el("div", { class: "panel", style: "margin-bottom:0;" }, children));
  }

  document.getElementById("news-check-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await loadNews(document.getElementById("ref_ts").value.trim());
    flashEl(document.getElementById("news-status-banner"));
    toast("Status blackout berita diperbarui.", "info");
  });
  document.getElementById("btn-news-now").addEventListener("click", async () => {
    document.getElementById("ref_ts").value = "";
    await loadNews("");
    flashEl(document.getElementById("news-status-banner"));
    toast("Menampilkan jadwal berita waktu sekarang.", "info");
  });
  document.getElementById("btn-sample-news").addEventListener("click", () => {
    document.getElementById("news_text").value =
      "US inflation (CPI) rises unexpectedly while strong NFP labor data keeps Fed hawkish and dollar rally continues.";
    toast("Contoh teks berita diisi. Klik 'Analisis Sentimen'.", "info");
  });
  document.getElementById("sentiment-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = e.currentTarget.querySelector('button[type="submit"]');
    setBusy(btn, true, "Menganalisis...");
    try {
      await analyzeSentiment();
      flashEl(document.getElementById("sentiment-result"), true);
      toast("Analisis sentimen selesai.", "success");
    } finally {
      setBusy(btn, false);
    }
  });

  loadNews("");
})();
