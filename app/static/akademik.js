/**
 * akademik.js — Halaman Originalitas 100% RPL3504 (JB16_Integrasi_Web).
 */
(function () {
  const { el, renderNavbar, fmtNum, fmtPct, renderCandleChart, toast, setBusy, flashEl } = window.FXUI;
  renderNavbar("/akademik");

  let samples = [];

  async function initInfo() {
    const res = await fetch("/api/academic/info");
    const d = await res.json();
    samples = d.samples || [];

    const sel = document.getElementById("jb16-sample-select");
    sel.textContent = "";
    samples.forEach((s, idx) => {
      sel.appendChild(el("option", { value: String(idx), text: `${s.date} · Close ${fmtNum(s.close, 5)}` }));
    });
    if (samples.length) {
      fillSample(0);
    }

    const m = d.metrics || {};
    const reg = m.regresi || {};
    const clf = m.klasifikasi || {};
    const mHost = document.getElementById("jb16-metrics-host");
    mHost.textContent = "";
    mHost.appendChild(el("p", {
      class: "muted",
      text: `Split asli: ${m.train_rows ?? "-"} baris latih · ${m.test_rows ?? "-"} baris uji.`,
    }));
    mHost.appendChild(el("table", {}, [
      el("thead", {}, el("tr", {}, [el("th", { text: "Model JB16" }), el("th", { text: "Metrik Asli" })])),
      el("tbody", {}, [
        el("tr", {}, [
          el("td", { text: clf.model || "SVC(linear)" }),
          el("td", { class: "num" }, [
            el("span", { class: "nowrap", text: `Acc ${(clf.Accuracy * 100).toFixed(2)}%` }),
            document.createTextNode(" | "),
            el("span", { class: "nowrap", text: `F1 ${clf.F1_Macro}` }),
            document.createTextNode(" | "),
            el("span", { class: "nowrap", text: `AUC ${clf.ROC_AUC}` }),
          ]),
        ]),
        el("tr", {}, [
          el("td", { text: reg.model || "Ridge(alpha=0.1)" }),
          el("td", { class: "num" }, [
            el("span", { class: "nowrap", text: `MAE ${reg.MAE}` }),
            document.createTextNode(" | "),
            el("span", { class: "nowrap", text: `RMSE ${reg.RMSE}` }),
            document.createTextNode(" | "),
            el("span", { class: "nowrap", text: `R2 ${reg.R2}` }),
          ]),
        ]),
      ]),
    ]));
    mHost.appendChild(el("p", { class: "muted", style: "margin-top:10px;", text: d.honest_audit_note || "" }));

    const modHost = document.getElementById("jb16-modules-host");
    modHost.textContent = "";
    modHost.appendChild(el("table", {}, [
      el("thead", {}, el("tr", {}, [el("th", { text: "Jobsheet / Materi" }), el("th", { text: "Implementasi pada Proyek" })])),
      el("tbody", {}, (d.module_mapping || []).map((row) =>
        el("tr", {}, [el("td", {}, el("strong", { text: row.jobsheet })), el("td", { text: row.penerapan })])
      )),
    ]));
  }

  function fillSample(idx) {
    const s = samples[idx];
    if (!s) return;
    document.getElementById("acad_date").value = s.date;
    document.getElementById("acad_open").value = s.open;
    document.getElementById("acad_high").value = s.high;
    document.getElementById("acad_low").value = s.low;
    document.getElementById("acad_close").value = s.close;
    runAcademicPredict();
  }

  async function runAcademicPredict() {
    document.querySelectorAll("[data-aerr]").forEach((n) => (n.textContent = ""));
    const payload = {
      date: document.getElementById("acad_date").value,
      open: document.getElementById("acad_open").value,
      high: document.getElementById("acad_high").value,
      low: document.getElementById("acad_low").value,
      close: document.getElementById("acad_close").value,
    };

    const res = await fetch("/api/academic/predict", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const d = await res.json();
    if (res.status === 422) {
      Object.entries(d.errors || {}).forEach(([k, msg]) => {
        const node = document.querySelector(`[data-aerr="${k}"]`);
        if (node) node.textContent = msg;
      });
      return;
    }

    const host = document.getElementById("jb16-result");
    host.textContent = "";
    host.appendChild(el("h2", { text: `Hasil Model JB16: Arah ${d.direction}` }));
    host.appendChild(el("div", { class: "grid-3" }, [
      el("div", { class: "stat-card" }, [
        el("div", { class: "stat-label", text: "Klasifikasi (SVC Linear)" }),
        el("div", { class: "stat-value", text: d.direction }),
        el("div", { class: "stat-note", text: `P(Naik) ${fmtPct(d.prob_naik * 100, 1)} · P(Turun) ${fmtPct(d.prob_turun * 100, 1)}` }),
      ]),
      el("div", { class: "stat-card" }, [
        el("div", { class: "stat-label", text: "Regresi Close (Ridge)" }),
        el("div", { class: "stat-value", text: fmtNum(d.next_close, 5) }),
        el("div", { class: "stat-note", text: `Selisih ${d.difference >= 0 ? "+" : ""}${fmtNum(d.difference, 5)}` }),
      ]),
      el("div", { class: "stat-card" }, [
        el("div", { class: "stat-label", text: "Konsistensi Dua Model" }),
        el("div", { class: "stat-value", text: d.conflict ? "Konflik" : "Sepakat" }),
        el("div", { class: "stat-note", text: d.conflict ? "SVC & Ridge berlawanan arah" : "SVC & Ridge searah" }),
      ]),
    ]));

    const df = d.derived_features || {};
    host.appendChild(el("h3", { text: "4 Fitur Turunan Asli JB16 + Day_of_Week" }));
    host.appendChild(el("table", {}, [
      el("thead", {}, el("tr", {}, [el("th", { text: "Fitur" }), el("th", { class: "num", text: "Nilai" })])),
      el("tbody", {}, Object.entries(df).map(([k, v]) =>
        el("tr", {}, [el("td", { text: k }), el("td", { class: "num", text: String(v) })])
      )),
    ]));

    renderCandleChart(document.getElementById("jb16-candle"), [{
      timestamp: payload.date,
      open: Number(payload.open),
      high: Number(payload.high),
      low: Number(payload.low),
      close: Number(payload.close),
    }], { entry: Number(payload.close), take_profit: d.next_close });
  }

  document.getElementById("btn-jb16-fill").addEventListener("click", () => {
    const idx = Number(document.getElementById("jb16-sample-select").value || 0);
    fillSample(idx);
    toast("Contoh data harian JB16 diisi.", "info");
  });
  document.getElementById("jb16-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = e.currentTarget.querySelector('button[type="submit"]');
    setBusy(btn, true, "Memproses...");
    try {
      await runAcademicPredict();
      const resHost = document.getElementById("jb16-result");
      flashEl(resHost, true);
      toast("Prediksi model JB16 selesai.", "success");
    } finally {
      setBusy(btn, false);
    }
  });

  initInfo();
})();
