/**
 * common.js — Helper aman DOM, navigasi aktif, formatter angka EUR/USD, dan chart SVG.
 */
(function () {
  const NAV_ITEMS = [
    { href: "/", label: "Beranda" },
    { href: "/trading", label: "Sinyal Trading" },
    { href: "/backtest", label: "Backtest" },
    { href: "/akademik", label: "Akademik" },
    { href: "/berita", label: "Berita & AI" },
  ];

  function el(tag, attrs = {}, children = []) {
    const node = document.createElement(tag);
    Object.entries(attrs).forEach(([k, v]) => {
      if (v === null || v === undefined) return;
      if (k === "class") node.className = v;
      else if (k === "text") node.textContent = v;
      else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2).toLowerCase(), v);
      else node.setAttribute(k, String(v));
    });
    (Array.isArray(children) ? children : [children]).forEach((c) => {
      if (c === null || c === undefined) return;
      node.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
    });
    return node;
  }

  function svgEl(tag, attrs = {}) {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, String(v)));
    return node;
  }

  function renderNavbar(activePath) {
    const host = document.getElementById("topbar");
    if (!host) return;
    host.textContent = "";
    const brand = el("a", { href: "/", class: "brand" }, [
      el("span", { class: "brand-mark", text: "FX" }),
      el("span", { text: "EUR/USD Studio" }),
    ]);
    const nav = el("nav", { class: "nav-links", "aria-label": "Navigasi utama" },
      NAV_ITEMS.map((item) =>
        el("a", {
          href: item.href,
          class: `nav-link${item.href === activePath ? " active" : ""}`,
          text: item.label,
        })
      )
    );
    host.appendChild(el("div", { class: "topbar-inner" }, [brand, nav]));
  }

  function fmtNum(val, digits = 5) {
    const n = Number(val);
    if (!Number.isFinite(n)) return "-";
    return n.toFixed(digits);
  }

  function fmtUsd(val) {
    const n = Number(val);
    if (!Number.isFinite(n)) return "-";
    const sign = n < 0 ? "-" : "";
    return `${sign}$${Math.abs(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  }

  function fmtPct(val, digits = 2) {
    const n = Number(val);
    if (!Number.isFinite(n)) return "-";
    return `${n.toFixed(digits)}%`;
  }

  function renderCandleChart(svgNode, bars, levels = null) {
    if (!svgNode) return;
    svgNode.textContent = "";
    if (!bars || !bars.length) return;

    const W = 680, H = 250, padL = 14, padR = 116, padT = 16, padB = 26;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;
    svgNode.setAttribute("viewBox", `0 0 ${W} ${H}`);

    let minP = Math.min(...bars.map((b) => b.low));
    let maxP = Math.max(...bars.map((b) => b.high));
    if (levels) {
      ["entry", "stop_loss", "take_profit"].forEach((k) => {
        if (Number.isFinite(levels[k])) {
          minP = Math.min(minP, levels[k]);
          maxP = Math.max(maxP, levels[k]);
        }
      });
    }
    const pad = Math.max(0.0005, (maxP - minP) * 0.12);
    const lo = minP - pad, hi = maxP + pad;
    const yOf = (p) => padT + ((hi - p) / (hi - lo)) * plotH;

    // Grid horizontal
    for (let i = 0; i <= 4; i++) {
      const val = lo + ((hi - lo) * i) / 4;
      const y = yOf(val);
      svgNode.appendChild(svgEl("line", { x1: padL, y1: y, x2: W - padR, y2: y, stroke: "#e2e8f0", "stroke-width": 1 }));
      const lbl = svgEl("text", { x: W - padR + 6, y: y + 4, fill: "#64748b", "font-size": 11 });
      lbl.textContent = val.toFixed(5);
      svgNode.appendChild(lbl);
    }

    // Candles
    const step = plotW / bars.length;
    const bw = Math.max(4, Math.min(18, step * 0.62));
    bars.forEach((b, idx) => {
      const cx = padL + idx * step + step / 2;
      const bull = b.close >= b.open;
      const color = bull ? "#0f766e" : "#b91c1c";
      svgNode.appendChild(svgEl("line", { x1: cx, y1: yOf(b.high), x2: cx, y2: yOf(b.low), stroke: color, "stroke-width": 1.6 }));
      const topY = yOf(Math.max(b.open, b.close));
      const botY = yOf(Math.min(b.open, b.close));
      svgNode.appendChild(svgEl("rect", {
        x: cx - bw / 2,
        y: topY,
        width: bw,
        height: Math.max(2, botY - topY),
        fill: color,
        rx: 1.5,
      }));
    });

    // Trade plan horizontal lines (Entry, SL, TP) with right-margin non-overlapping tags
    if (levels) {
      const rawSpecs = [
        { key: "take_profit", label: "TP", color: "#0f766e", dash: "4 3" },
        { key: "entry", label: "Entry", color: "#0f172a", dash: "2 2" },
        { key: "stop_loss", label: "SL", color: "#b91c1c", dash: "4 3" },
      ]
        .filter((s) => Number.isFinite(levels[s.key]))
        .map((s) => ({ ...s, val: levels[s.key], y: yOf(levels[s.key]) }))
        .sort((a, b) => a.y - b.y);

      let lastTagY = -999;
      rawSpecs.forEach((s) => {
        svgNode.appendChild(svgEl("line", {
          x1: padL, y1: s.y, x2: W - padR, y2: s.y,
          stroke: s.color, "stroke-width": 1.5, "stroke-dasharray": s.dash,
        }));
        const tagY = Math.max(padT + 8, Math.min(H - padB - 4, Math.max(s.y, lastTagY + 16)));
        lastTagY = tagY;
        svgNode.appendChild(svgEl("rect", {
          x: W - padR + 4, y: tagY - 10, width: padR - 8, height: 15,
          rx: 4, fill: "#ffffff", stroke: s.color, "stroke-width": 1,
        }));
        const tag = svgEl("text", { x: W - padR + 9, y: tagY + 1, fill: s.color, "font-size": 10.5, "font-weight": 700 });
        tag.textContent = `${s.label} ${s.val.toFixed(5)}`;
        svgNode.appendChild(tag);
      });
    }

    // First & last timestamps
    if (bars.length >= 1) {
      const tFirst = svgEl("text", { x: padL, y: H - 6, fill: "#64748b", "font-size": 11 });
      tFirst.textContent = bars[0].timestamp || "";
      svgNode.appendChild(tFirst);
      const tLast = svgEl("text", { x: W - padR, y: H - 6, "text-anchor": "end", fill: "#64748b", "font-size": 11 });
      tLast.textContent = bars[bars.length - 1].timestamp || "";
      svgNode.appendChild(tLast);
    }
  }

  function renderEquityChart(svgNode, curve) {
    if (!svgNode) return;
    svgNode.textContent = "";
    if (!curve || curve.length < 2) return;

    const W = 720, H = 260, padL = 58, padR = 18, padT = 16, padB = 28;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;
    svgNode.setAttribute("viewBox", `0 0 ${W} ${H}`);

    const vals = curve.flatMap((c) => [c.equity_gross, c.equity_net]);
    const minV = Math.min(...vals);
    const maxV = Math.max(...vals);
    const pad = Math.max(5, (maxV - minV) * 0.12);
    const lo = minV - pad, hi = maxV + pad;
    const xOf = (i) => padL + (i / (curve.length - 1)) * plotW;
    const yOf = (v) => padT + ((hi - v) / (hi - lo)) * plotH;

    for (let i = 0; i <= 4; i++) {
      const v = lo + ((hi - lo) * i) / 4;
      const y = yOf(v);
      svgNode.appendChild(svgEl("line", { x1: padL, y1: y, x2: W - padR, y2: y, stroke: "#e2e8f0", "stroke-width": 1 }));
      const lbl = svgEl("text", { x: padL - 6, y: y + 4, "text-anchor": "end", fill: "#64748b", "font-size": 11 });
      lbl.textContent = `$${v.toFixed(0)}`;
      svgNode.appendChild(lbl);
    }

    const ptsGross = curve.map((c, i) => `${xOf(i).toFixed(1)},${yOf(c.equity_gross).toFixed(1)}`).join(" ");
    const ptsNet = curve.map((c, i) => `${xOf(i).toFixed(1)},${yOf(c.equity_net).toFixed(1)}`).join(" ");

    svgNode.appendChild(svgEl("polyline", { fill: "none", stroke: "#94a3b8", "stroke-width": 1.8, "stroke-dasharray": "4 3", points: ptsGross }));
    svgNode.appendChild(svgEl("polyline", { fill: "none", stroke: "#0f766e", "stroke-width": 2.4, points: ptsNet }));

    const t0 = svgEl("text", { x: padL, y: H - 6, fill: "#64748b", "font-size": 11 });
    t0.textContent = curve[0].timestamp;
    svgNode.appendChild(t0);
    const tN = svgEl("text", { x: W - padR, y: H - 6, "text-anchor": "end", fill: "#64748b", "font-size": 11 });
    tN.textContent = curve[curve.length - 1].timestamp;
    svgNode.appendChild(tN);
  }

  function toast(message, type = "info") {
    let stack = document.getElementById("fx-toast-stack");
    if (!stack) {
      stack = el("div", { id: "fx-toast-stack", class: "toast-stack", "aria-live": "polite" });
      document.body.appendChild(stack);
    }
    const item = el("div", { class: `toast toast-${type}`, text: message });
    stack.appendChild(item);
    setTimeout(() => {
      item.style.opacity = "0";
      item.style.transform = "translateY(6px)";
      setTimeout(() => item.remove(), 220);
    }, 3200);
  }

  function setBusy(btn, busy, busyText = "Memproses...") {
    if (!btn) return;
    if (busy) {
      if (!btn.dataset.origText) btn.dataset.origText = btn.textContent;
      btn.disabled = true;
      btn.classList.add("is-loading");
      btn.textContent = busyText;
    } else {
      btn.disabled = false;
      btn.classList.remove("is-loading");
      if (btn.dataset.origText) btn.textContent = btn.dataset.origText;
    }
  }

  function flashEl(node, scroll = false) {
    if (!node) return;
    node.classList.remove("flash-update");
    void node.offsetWidth;
    node.classList.add("flash-update");
    if (scroll) {
      node.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }

  window.FXUI = {
    el,
    renderNavbar,
    fmtNum,
    fmtUsd,
    fmtPct,
    renderCandleChart,
    renderEquityChart,
    toast,
    setBusy,
    flashEl,
  };
})();
