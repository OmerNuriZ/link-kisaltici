"use strict";

(function () {
  const $ = (id) => document.getElementById(id);
  const SVG_NS = "http://www.w3.org/2000/svg";

  const form = $("link-form");
  const urlInput = $("url");
  const aliasInput = $("alias");
  const expiresInput = $("expires");
  const passwordInput = $("password");
  const maxClicksInput = $("max-clicks");
  const moreOptions = $("more-options");
  const submitBtn = $("submit-btn");
  const formMsg = $("form-msg");
  const result = $("result");
  const resultLink = $("result-link");
  const copyBtn = $("copy-btn");
  const copyMsg = $("copy-msg");
  const listMsg = $("list-msg");
  const linkList = $("link-list");
  const emptyState = $("empty-state");
  const refreshBtn = $("refresh-btn");
  const searchInput = $("search");
  const toastsEl = $("toasts");
  const dialog = $("detail-dialog");
  const detailTitle = $("detail-title");
  const detailBody = $("detail-body");
  const sumLinks = $("sum-links");
  const sumClicks = $("sum-clicks");
  const sumToday = $("sum-today");
  const sumTop = $("sum-top");
  const filterSelect = $("filter");
  const statsBody = $("stats-body");
  const statsCode = new URLSearchParams(location.search).get("link");

  const FIELD_LABELS = {
    url: "URL",
    alias: "Kısa ad",
    expires_days: "Geçerlilik (gün)",
    password: "Şifre",
    max_clicks: "Tıklama sınırı",
  };
  const MSG_MAP = {
    "Field required": "Bu alan zorunlu.",
    "Input should be a valid integer": "Geçerli bir tam sayı girin.",
    "Input should be a valid integer, unable to parse string as an integer": "Geçerli bir tam sayı girin.",
    "Input should be a valid URL, relative URL without a base": "Geçerli bir URL girin (http veya https).",
    "Geçersiz URL": "Geçerli bir URL girin.",
    "URL en fazla 2048 karakter olabilir": "En fazla 2048 karakter olabilir.",
    "URL yalnızca http veya https olmalı ve host içermeli": "Yalnızca http veya https adresleri kabul edilir.",
    "Alias 3-32 karakter olmalı; harf, rakam, _ ve - kullanılabilir": "3-32 karakter olmalı; harf, rakam, _ ve - kullanılabilir.",
    "Bu alias kullanılamaz": "Bu kısa ad kullanılamaz.",
    "expires_days 1-3650 arasında olmalı": "1 ile 3650 gün arasında olmalı.",
    "Alias zaten kullanımda": "Bu kısa ad zaten kullanımda.",
  };

  let allLinks = [];
  let lastShort = "";
  let copyTimer = 0;
  let listLoading = false;
  let queuedLoad = null;
  let detailRequest = 0;

  /* ---------- Tema ---------- */

  const themeBtn = $("theme-toggle");
  function applyTheme(theme) {
    document.documentElement.dataset.theme = theme;
    themeBtn.textContent = theme === "dark" ? "☀" : "◐";
    themeBtn.setAttribute("aria-label", theme === "dark" ? "Açık temaya geç" : "Koyu temaya geç");
  }
  applyTheme(document.documentElement.dataset.theme ||
    (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  themeBtn.addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    applyTheme(next);
    try { localStorage.setItem("theme", next); } catch (err) { /* depolama kapalı */ }
  });

  /* ---------- Kenar çubuğu ---------- */

  const sideBtn = $("side-toggle");
  function labelSide() {
    const closed = document.documentElement.classList.contains("collapsed");
    sideBtn.textContent = closed ? "»" : "«";
    sideBtn.setAttribute("aria-label", closed ? "Kenar çubuğunu aç" : "Kenar çubuğunu daralt");
    sideBtn.setAttribute("aria-expanded", String(!closed));
    sideBtn.title = sideBtn.getAttribute("aria-label");
  }
  labelSide();
  sideBtn.addEventListener("click", () => {
    const closed = document.documentElement.classList.toggle("collapsed");
    try { localStorage.setItem("side", closed ? "closed" : "open"); } catch (err) { /* depolama kapalı */ }
    labelSide();
  });
  for (const a of document.querySelectorAll("nav a")) a.title = a.textContent.trim();

  function siteAvatar(url) {
    let host = "?";
    try { host = new URL(url).hostname.replace(/^www\./, "") || "?"; } catch (err) { /* geçersiz adres */ }
    const el = document.createElement("span");
    el.className = "avatar";
    el.setAttribute("aria-hidden", "true");
    el.textContent = host[0];
    el.style.setProperty("--hue", String([...host].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 360, 0)));
    el.title = host;
    return el;
  }

  function formatNumber(value) {
    const n = Number(value) || 0;
    try {
      return n.toLocaleString("tr-TR");
    } catch (err) {
      return String(n);
    }
  }

  // Sayılar yalnız ilk açılışta sıfırdan sayar.
  function countUp(el, value) {
    const target = Number(value) || 0;
    const still = document.documentElement.classList.contains("ready") ||
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (still || document.hidden || target === 0) {
      el.textContent = formatNumber(target);
      return;
    }
    const start = performance.now();
    (function step(now) {
      const t = Math.min(1, Math.max(0, (now - start) / 700));
      el.textContent = formatNumber(Math.round(target * (1 - Math.pow(1 - t, 3))));
      if (t < 1) requestAnimationFrame(step);
    })(start);
  }

  function toast(message, type) {
    const el = document.createElement("div");
    el.className = "toast" + (type === "error" ? " toast-error" : type === "success" ? " toast-success" : "");
    el.textContent = message;
    toastsEl.appendChild(el);
    window.setTimeout(() => el.remove(), 3200);
  }

  function setAlert(el, messages) {
    el.replaceChildren();
    if (!messages || messages.length === 0) {
      el.hidden = true;
      return;
    }
    for (const message of messages) {
      const line = document.createElement("div");
      line.textContent = message;
      el.appendChild(line);
    }
    el.hidden = false;
  }

  async function parseErrorResponse(res) {
    let data = null;
    try {
      data = await res.json();
    } catch (err) {
      data = null;
    }
    const messages = [];
    if (data && Array.isArray(data.detail)) {
      for (const entry of data.detail) {
        if (typeof entry === "string") {
          messages.push(MSG_MAP[entry] || entry);
          continue;
        }
        if (!entry || typeof entry.msg !== "string") continue;
        let message = entry.msg.trim().replace(/^Value error,\s*/i, "");
        message = MSG_MAP[message] || message;
        const field = Array.isArray(entry.loc) ? entry.loc[entry.loc.length - 1] : null;
        const label = typeof field === "string" ? FIELD_LABELS[field] : null;
        messages.push(label ? label + ": " + message : message);
      }
    } else if (data && typeof data.detail === "string" && data.detail.trim()) {
      const detail = data.detail.trim();
      messages.push(MSG_MAP[detail] || detail);
    }
    if (messages.length === 0) {
      messages.push(res.status === 409
        ? "Bu kısa ad zaten kullanılıyor."
        : "İşlem tamamlanamadı (HTTP " + res.status + ").");
    }
    return messages;
  }

  function shortUrlFor(code) {
    return location.origin + "/" + encodeURIComponent(String(code));
  }

  function focusField(input) {
    if (moreOptions && !moreOptions.open && moreOptions.contains(input)) moreOptions.open = true;
    input.focus();
  }

  form?.addEventListener("invalid", (event) => {
    if (moreOptions && moreOptions.contains(event.target)) moreOptions.open = true;
  }, true);

  function isHttpUrl(value) {
    try {
      const parsed = new URL(value);
      return parsed.protocol === "http:" || parsed.protocol === "https:";
    } catch (err) {
      return false;
    }
  }

  function describeExpiry(value) {
    if (!value) return "Süresiz";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return String(value);
    const text = date.toLocaleString("tr-TR", { dateStyle: "short", timeStyle: "short" });
    return date.getTime() <= Date.now() ? "Süresi doldu (" + text + ")" : text;
  }

  function formatDay(value) {
    const parts = String(value).split("-");
    return parts.length === 3 ? parts[2] + "." + parts[1] + "." + parts[0] : String(value);
  }

  function externalLink(className, text, url) {
    const anchor = document.createElement("a");
    anchor.className = className;
    anchor.textContent = text;
    if (isHttpUrl(url)) {
      anchor.href = url;
      anchor.target = "_blank";
      anchor.rel = "noopener noreferrer";
    }
    return anchor;
  }

  function actionButton(label, ariaLabel, onClick, extraClass) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "secondary" + (extraClass ? " " + extraClass : "");
    button.textContent = label;
    button.setAttribute("aria-label", ariaLabel);
    button.addEventListener("click", onClick);
    return button;
  }

  function badge(text, kind, title) {
    const el = document.createElement("span");
    el.className = "badge" + (kind ? " badge-" + kind : "");
    el.textContent = text;
    if (title) el.title = title;
    return el;
  }

  /* ---------- Özet ---------- */

  async function loadSummary(silent) {
    if (!sumLinks) return;
    try {
      const res = await fetch("/api/summary", { cache: "no-store" });
      if (!res.ok) {
        if (!silent) toast("Özet yüklenemedi (HTTP " + res.status + ").", "error");
        return;
      }
      const data = await res.json();
      countUp(sumLinks, data.total_links);
      countUp(sumClicks, data.total_clicks);
      countUp(sumToday, data.today_clicks);
      if (data.top && data.top.code) {
        const clicks = Number(data.top.clicks) || 0;
        sumTop.textContent = "/" + data.top.code + " (" + formatNumber(clicks) + ")";
        sumTop.title = "/" + data.top.code + ", " + formatNumber(clicks) + " tıklama";
      } else {
        sumTop.textContent = "—";
        sumTop.title = "Henüz tıklama yok";
      }
    } catch (err) {
      if (!silent) toast("Özet yüklenemedi. Sunucuya ulaşılamıyor.", "error");
    }
  }

  /* ---------- Liste ---------- */

  function buildLinkItem(link) {
    const code = String(link.code);
    const shortUrl = shortUrlFor(code);
    const clicks = Number(link.clicks) || 0;

    const item = document.createElement("li");
    item.className = "link-item";

    const main = document.createElement("div");
    main.className = "link-main";

    const shortLink = externalLink("short-link", code, shortUrl);
    shortLink.title = shortUrl;
    const targetLink = externalLink("target-link", String(link.url), link.url);
    targetLink.title = String(link.url);

    const meta = document.createElement("div");
    meta.className = "meta";

    const clicksEl = document.createElement("span");
    clicksEl.append("Tıklama: ");
    const clicksStrong = document.createElement("strong");
    clicksStrong.textContent = formatNumber(clicks);
    clicksEl.appendChild(clicksStrong);

    const expiryEl = document.createElement("span");
    expiryEl.textContent = "Geçerlilik: " + describeExpiry(link.expires_at);

    meta.append(clicksEl, expiryEl);

    if (link.has_password) {
      meta.appendChild(badge("Şifreli", "lock", "Bu link şifreyle korunuyor"));
    }
    const limit = Number(link.max_clicks) || 0;
    if (limit > 0) {
      meta.appendChild(badge("Sınır: " + formatNumber(limit), "limit", "En fazla " + formatNumber(limit) + " tıklama"));
    }

    main.append(shortLink, targetLink, meta);

    const actions = document.createElement("div");
    actions.className = "link-actions";
    actions.append(
      actionButton("Kopyala", "Kopyala: " + shortUrl, () => copyShort(shortUrl)),
      actionButton("İstatistik", "İstatistik: " + shortUrl, () => { location.href = "/istatistik?link=" + encodeURIComponent(code); }),
      actionButton("QR", "QR kod: " + shortUrl, () => openQr(code)),
      actionButton("Sil", "Sil: " + shortUrl, () => deleteLink(code), "btn-danger")
    );

    item.append(siteAvatar(link.url), main, actions);
    return item;
  }

  function isClosed(link) {
    const expired = link.expires_at && new Date(link.expires_at).getTime() <= Date.now();
    const limit = Number(link.max_clicks) || 0;
    return Boolean(expired) || (limit > 0 && (Number(link.clicks) || 0) >= limit);
  }

  function renderFiltered() {
    const query = searchInput ? searchInput.value.trim().toLowerCase() : "";
    const filter = filterSelect ? filterSelect.value : "";
    let items = allLinks.filter((link) =>
      (String(link.code).toLowerCase().includes(query) || String(link.url).toLowerCase().includes(query)) &&
      (filter !== "active" || !isClosed(link)) &&
      (filter !== "closed" || isClosed(link)) &&
      (filter !== "password" || link.has_password));
    if (linkList.dataset.sort === "clicks") items.sort((a, b) => b.clicks - a.clicks);
    const limit = Number(linkList.dataset.limit) || 0;
    if (limit) items = items.slice(0, limit);

    linkList.replaceChildren(...items.map(buildLinkItem));
    emptyState.textContent = allLinks.length === 0 ? "Henüz link yok." : "Aramanızla eşleşen link yok.";
    emptyState.hidden = items.length > 0;
  }

  async function loadLinks(options) {
    if (!linkList) return;
    const silent = !!(options && options.silent);
    if (listLoading) {
      queuedLoad = options || {};
      return;
    }
    listLoading = true;
    if (!silent) setAlert(listMsg, []);
    try {
      const res = await fetch("/api/links", { cache: "no-store" });
      if (!res.ok) {
        const messages = await parseErrorResponse(res);
        if (!silent) {
          setAlert(listMsg, messages);
          toast(messages.join(" "), "error");
        }
        return;
      }
      const links = await res.json();
      allLinks = Array.isArray(links) ? links : [];
      renderFiltered();
      setAlert(listMsg, []);
    } catch (err) {
      if (!silent) {
        setAlert(listMsg, ["Linkler yüklenemedi. Sunucuya ulaşılamıyor."]);
        toast("Linkler yüklenemedi. Sunucuya ulaşılamıyor.", "error");
      }
    } finally {
      listLoading = false;
      if (queuedLoad !== null) {
        const next = queuedLoad;
        queuedLoad = null;
        loadLinks(next);
      }
    }
  }

  async function deleteLink(code) {
    const shortUrl = shortUrlFor(code);
    if (!window.confirm(shortUrl + " adresindeki link silinsin mi? Bu işlem geri alınamaz.")) return;
    try {
      const res = await fetch("/api/links/" + encodeURIComponent(code), { method: "DELETE" });
      if (!res.ok) {
        const messages = await parseErrorResponse(res);
        toast(messages.join(" "), "error");
        return;
      }
      toast("Link silindi.", "success");
      loadLinks({ silent: true });
      loadSummary(true);
      loadStats();
    } catch (err) {
      toast("Link silinemedi. Sunucuya ulaşılamıyor.", "error");
    }
  }

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (err) {
      /* Pano API'si yoksa aşağıdaki yönteme geçilir. */
    }
    const textarea = document.createElement("textarea");
    textarea.value = text;
    textarea.setAttribute("readonly", "");
    textarea.style.position = "fixed";
    textarea.style.top = "-1000px";
    textarea.style.opacity = "0";
    document.body.appendChild(textarea);
    textarea.select();
    let ok = false;
    try {
      ok = document.execCommand("copy");
    } catch (err) {
      ok = false;
    }
    textarea.remove();
    return ok;
  }

  async function copyShort(text) {
    const ok = await copyText(text);
    if (ok) {
      toast("Kopyalandı", "success");
    } else {
      toast("Kopyalanamadı; linki seçip elle kopyalayabilirsiniz.", "error");
    }
  }

  /* ---------- Dialog ---------- */

  function showDialog() {
    if (typeof dialog.showModal === "function") {
      if (!dialog.open) dialog.showModal();
    } else {
      dialog.setAttribute("open", "");
    }
  }

  function svgEl(name) {
    return document.createElementNS(SVG_NS, name);
  }

  function buildDailyChart(days, total) {
    const section = document.createElement("section");
    section.className = "chart";

    const heading = document.createElement("h3");
    heading.textContent = "Günlük tıklama";
    section.appendChild(heading);

    const data = days
      .map((d) => ({ date: String(d.date), count: Number(d.count) || 0 }))
      .sort((a, b) => a.date.localeCompare(b.date));

    if (data.length === 0) {
      const note = document.createElement("p");
      note.className = "note";
      note.textContent = "Henüz günlük tıklama verisi yok.";
      section.appendChild(note);
      return section;
    }

    const VW = 600, VH = 210, padL = 12, padR = 12, padT = 16, padB = 20;
    const innerW = VW - padL - padR;
    const innerH = VH - padT - padB;
    const base = padT + innerH;
    const max = Math.max(1, ...data.map((d) => d.count));
    const round = (n) => Math.round(n * 10) / 10;

    const points = data.map((d, i) => ({
      x: round(data.length === 1 ? VW / 2 : padL + (i * innerW) / (data.length - 1)),
      y: round(base - (d.count / max) * innerH),
      day: d,
    }));

    let linePoints = points;
    if (points.length === 1) {
      linePoints = [{ x: padL, y: points[0].y }, { x: VW - padR, y: points[0].y }];
    }

    const svg = svgEl("svg");
    svg.setAttribute("class", "spark");
    svg.setAttribute("viewBox", "0 0 " + VW + " " + VH);
    svg.setAttribute("role", "group");
    svg.setAttribute("aria-label", "Günlük tıklama grafiği; toplam " + total + " tıklama");

    for (const frac of [0, 0.5, 1]) {
      const line = svgEl("line");
      line.setAttribute("class", "spark-grid");
      line.setAttribute("x1", String(padL));
      line.setAttribute("x2", String(VW - padR));
      line.setAttribute("y1", String(round(padT + innerH * frac)));
      line.setAttribute("y2", String(round(padT + innerH * frac)));
      svg.appendChild(line);
    }

    const area = svgEl("path");
    area.setAttribute("class", "spark-area");
    let areaD = "M " + linePoints[0].x + " " + base;
    for (const p of linePoints) areaD += " L " + p.x + " " + p.y;
    areaD += " L " + linePoints[linePoints.length - 1].x + " " + base + " Z";
    area.setAttribute("d", areaD);
    svg.appendChild(area);

    const path = svgEl("path");
    path.setAttribute("class", "spark-line");
    path.setAttribute("pathLength", "1");
    let lineD = "";
    linePoints.forEach((p, i) => {
      lineD += (i === 0 ? "M " : " L ") + p.x + " " + p.y;
    });
    path.setAttribute("d", lineD);
    svg.appendChild(path);

    for (const p of points) {
      const dot = svgEl("circle");
      dot.setAttribute("class", "spark-dot");
      dot.setAttribute("cx", String(p.x));
      dot.setAttribute("cy", String(p.y));
      dot.setAttribute("r", "4");
      const text = formatDay(p.day.date) + ": " + formatNumber(p.day.count) + " tıklama";
      dot.setAttribute("tabindex", "0");
      dot.setAttribute("aria-label", text);
      dot.addEventListener("focus", () => showTip(p));
      dot.addEventListener("blur", hideTip);
      p.dot = dot;
      p.text = text;
      svg.appendChild(dot);
    }

    const firstLabel = svgEl("text");
    firstLabel.setAttribute("x", String(points.length === 1 ? VW / 2 : padL));
    firstLabel.setAttribute("y", String(VH - 4));
    firstLabel.setAttribute("text-anchor", points.length === 1 ? "middle" : "start");
    firstLabel.setAttribute("fill", "currentColor");
    firstLabel.setAttribute("font-size", "11");
    firstLabel.setAttribute("opacity", ".6");
    firstLabel.textContent = formatDay(data[0].date);
    svg.appendChild(firstLabel);

    if (data.length > 1) {
      const lastLabel = svgEl("text");
      lastLabel.setAttribute("x", String(VW - padR));
      lastLabel.setAttribute("y", String(VH - 4));
      lastLabel.setAttribute("text-anchor", "end");
      lastLabel.setAttribute("fill", "currentColor");
      lastLabel.setAttribute("font-size", "11");
      lastLabel.setAttribute("opacity", ".6");
      lastLabel.textContent = formatDay(data[data.length - 1].date);
      svg.appendChild(lastLabel);
    }

    const box = document.createElement("div");
    box.className = "chart-box";
    const tip = document.createElement("div");
    tip.className = "chart-tip";
    tip.hidden = true;
    box.append(svg, tip);

    function showTip(p) {
      for (const other of points) other.dot.classList.toggle("active", other === p);
      tip.textContent = p.text;
      tip.hidden = false;
      // Kutu kenardan taşmasın diye yatay konum sınırlanır.
      const width = box.clientWidth;
      const half = tip.offsetWidth / 2;
      tip.style.left = Math.min(width - half, Math.max(half, (p.x / VW) * width)) + "px";
      tip.style.top = (p.y / VH) * svg.getBoundingClientRect().height + "px";
    }
    function hideTip() {
      tip.hidden = true;
      for (const p of points) p.dot.classList.remove("active");
    }
    svg.addEventListener("pointermove", (event) => {
      const rect = svg.getBoundingClientRect();
      const x = ((event.clientX - rect.left) / rect.width) * VW;
      showTip(points.reduce((a, b) => (Math.abs(b.x - x) < Math.abs(a.x - x) ? b : a)));
    });
    svg.addEventListener("pointerleave", hideTip);

    section.appendChild(box);
    return section;
  }

  function buildBarSection(title, entries) {
    const section = document.createElement("section");
    const heading = document.createElement("h3");
    heading.textContent = title;
    section.appendChild(heading);

    const items = (Array.isArray(entries) ? entries : []).filter(
      (entry) => entry && typeof entry === "object"
    );
    if (items.length === 0) {
      const note = document.createElement("p");
      note.className = "note";
      note.textContent = "Veri yok.";
      section.appendChild(note);
      return section;
    }

    const max = Math.max(1, ...items.map((entry) => Number(entry.count) || 0));
    const list = document.createElement("ul");
    list.className = "bars";

    for (const entry of items) {
      const count = Number(entry.count) || 0;
      const name = entry.name ? String(entry.name) : "Bilinmiyor";

      const row = document.createElement("li");
      row.className = "bar-row";

      const label = document.createElement("span");
      label.className = "bar-label";
      label.textContent = name;
      label.title = name;

      const track = document.createElement("div");
      track.className = "bar-track";
      track.setAttribute("aria-hidden", "true");
      const fill = document.createElement("div");
      fill.className = "bar-fill";
      fill.style.width = ((count / max) * 100).toFixed(1) + "%";
      track.appendChild(fill);

      const value = document.createElement("span");
      value.className = "bar-value";
      value.textContent = formatNumber(count);

      row.append(label, track, value);
      list.appendChild(row);
    }

    section.appendChild(list);
    return section;
  }

  async function loadStats() {
    if (!statsBody) return;
    const url = statsCode ? "/api/links/" + encodeURIComponent(statsCode) + "/stats" : "/api/stats";
    let data;
    try {
      const res = await fetch(url, { cache: "no-store" });
      if (!res.ok) {
        setAlert(statsBody, await parseErrorResponse(res));
        statsBody.className = "alert";
        return;
      }
      data = await res.json();
    } catch (err) {
      statsBody.textContent = "İstatistik yüklenemedi. Sunucuya ulaşılamıyor.";
      return;
    }
    const total = Number(data.total) || 0;
    const summary = document.createElement("p");
    summary.className = "stat-total";
    summary.textContent = "Toplam tıklama: " + formatNumber(total);
    statsBody.replaceChildren(
      summary,
      buildDailyChart(data.daily, total),
      buildBarSection("Tarayıcılar", data.browsers),
      buildBarSection("Cihazlar", data.devices),
      buildBarSection("Kaynaklar", data.referrers)
    );
  }

  if (statsBody && statsCode) {
    $("stats-title").textContent = "/" + statsCode + " istatistikleri";
    document.querySelector(".summary").hidden = true;
    $("top-section").hidden = true;
  }

  function openQr(code) {
    const token = ++detailRequest;
    const shortUrl = shortUrlFor(code);
    detailTitle.textContent = code + " için QR kod";
    detailBody.replaceChildren();

    const img = document.createElement("img");
    img.className = "qr-image";
    img.width = 260;
    img.height = 260;
    img.alt = code + " kısa linki için QR kod";
    img.src = "/api/links/" + encodeURIComponent(code) + "/qr";
    img.addEventListener("error", () => {
      if (token !== detailRequest) return;
      const alert = document.createElement("div");
      alert.className = "alert";
      alert.setAttribute("role", "alert");
      alert.textContent = "QR kod yüklenemedi.";
      img.replaceWith(alert);
    });

    const link = externalLink("qr-link", shortUrl, shortUrl);
    const note = document.createElement("p");
    note.className = "note";
    note.textContent = location.hostname === "localhost" || location.hostname === "127.0.0.1"
      ? "Bu kod localhost adresini içerir; telefondan açılmaz."
      : "Bu kodu telefon kamerasıyla okutabilirsiniz.";

    detailBody.append(img, link, note);
    showDialog();
  }

  /* ---------- Form ---------- */

  form?.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!form.reportValidity()) return;

    const url = urlInput.value.trim();
    if (!url) {
      setAlert(formMsg, ["URL zorunlu."]);
      urlInput.focus();
      return;
    }

    const payload = { url: url };

    const alias = aliasInput.value.trim();
    if (alias !== "") payload.alias = alias;

    const expiresRaw = expiresInput.value.trim();
    if (expiresRaw !== "") {
      const days = Number(expiresRaw);
      if (!Number.isInteger(days) || days < 1 || days > 3650) {
        setAlert(formMsg, ["Geçerlilik 1 ile 3650 gün arasında bir tam sayı olmalı."]);
        focusField(expiresInput);
        return;
      }
      payload.expires_days = days;
    }

    const password = passwordInput.value;
    if (password !== "") payload.password = password;

    const maxRaw = maxClicksInput.value.trim();
    if (maxRaw !== "") {
      const maxClicks = Number(maxRaw);
      if (!Number.isInteger(maxClicks) || maxClicks < 1) {
        setAlert(formMsg, ["Tıklama sınırı 1 veya daha büyük bir tam sayı olmalı."]);
        focusField(maxClicksInput);
        return;
      }
      payload.max_clicks = maxClicks;
    }

    setAlert(formMsg, []);
    submitBtn.disabled = true;
    const oldLabel = submitBtn.textContent;
    submitBtn.textContent = "Kısaltılıyor…";

    try {
      const res = await fetch("/api/links", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        setAlert(formMsg, await parseErrorResponse(res));
        if (res.status === 409 && moreOptions) moreOptions.open = true;
        return;
      }
      const data = await res.json();
      lastShort = typeof data.short_url === "string" ? data.short_url : "";
      if (lastShort) {
        resultLink.href = lastShort;
        resultLink.textContent = lastShort;
        copyMsg.textContent = "";
        result.hidden = false;
      }
      form.reset();
      toast("Link oluşturuldu.", "success");
      loadLinks({ silent: true });
      loadSummary(true);
    } catch (err) {
      setAlert(formMsg, ["Sunucuya ulaşılamadı. Bağlantınızı kontrol edip tekrar deneyin."]);
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = oldLabel;
    }
  });

  copyBtn?.addEventListener("click", async () => {
    if (!lastShort) return;
    const ok = await copyText(lastShort);
    copyMsg.textContent = ok
      ? "Kısa link kopyalandı."
      : "Kopyalanamadı; linki seçip elle kopyalayabilirsiniz.";
    if (ok) {
      toast("Kopyalandı", "success");
    } else {
      toast("Kopyalanamadı; linki seçip elle kopyalayabilirsiniz.", "error");
    }
    window.clearTimeout(copyTimer);
    copyTimer = window.setTimeout(() => {
      copyMsg.textContent = "";
    }, 2500);
  });

  searchInput?.addEventListener("input", renderFiltered);
  filterSelect?.addEventListener("change", renderFiltered);
  refreshBtn?.addEventListener("click", () => {
    loadLinks({ silent: false });
    loadSummary(false);
  });
  window.addEventListener("focus", () => {
    loadLinks({ silent: true });
    loadSummary(true);
    loadStats();
  });

  loadLinks({ silent: false });
  loadSummary(false);
  loadStats();
  window.setTimeout(() => document.documentElement.classList.add("ready"), 1500);
})();
