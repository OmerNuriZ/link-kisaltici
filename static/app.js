"use strict";

(function () {
  const $ = (id) => document.getElementById(id);

  const form = $("link-form");
  const urlInput = $("url");
  const aliasInput = $("alias");
  const expiresInput = $("expires");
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
  const dialog = $("detail-dialog");
  const detailTitle = $("detail-title");
  const detailBody = $("detail-body");

  const FIELD_LABELS = { url: "URL", alias: "Kısa ad", expires_days: "Geçerlilik (gün)" };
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

  let lastShort = "";
  let copyTimer = 0;
  let listLoading = false;
  let queuedLoad = null;
  let detailRequest = 0;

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

  function actionButton(label, ariaLabel, onClick) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "secondary";
    button.textContent = label;
    button.setAttribute("aria-label", ariaLabel);
    button.addEventListener("click", onClick);
    return button;
  }

  function buildLinkItem(link) {
    const code = String(link.code);
    const shortUrl = shortUrlFor(code);
    const clicks = Number(link.clicks) || 0;

    const item = document.createElement("li");
    item.className = "link-item";

    const main = document.createElement("div");
    main.className = "link-main";

    const shortLink = externalLink("short-link", shortUrl, shortUrl);
    const targetLink = externalLink("target-link", String(link.url), link.url);
    targetLink.title = String(link.url);

    const meta = document.createElement("div");
    meta.className = "meta";

    const clicksEl = document.createElement("span");
    clicksEl.append("Tıklama: ");
    const clicksStrong = document.createElement("strong");
    clicksStrong.textContent = String(clicks);
    clicksEl.appendChild(clicksStrong);

    const expiryEl = document.createElement("span");
    expiryEl.textContent = "Son geçerlilik: " + describeExpiry(link.expires_at);

    meta.append(clicksEl, expiryEl);
    main.append(shortLink, targetLink, meta);

    const actions = document.createElement("div");
    actions.className = "link-actions";
    actions.append(
      actionButton("İstatistik", "İstatistik: " + shortUrl, () => openStats(code)),
      actionButton("QR", "QR kod: " + shortUrl, () => openQr(code))
    );

    item.append(main, actions);
    return item;
  }

  function renderLinks(links) {
    const items = Array.isArray(links) ? links : [];
    linkList.replaceChildren();
    if (items.length === 0) {
      emptyState.hidden = false;
      return;
    }
    emptyState.hidden = true;
    for (const link of items) {
      linkList.appendChild(buildLinkItem(link));
    }
  }

  async function loadLinks(options) {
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
        if (!silent) setAlert(listMsg, await parseErrorResponse(res));
        return;
      }
      const links = await res.json();
      renderLinks(links);
      setAlert(listMsg, []);
    } catch (err) {
      if (!silent) setAlert(listMsg, ["Linkler yüklenemedi. Sunucuya ulaşılamıyor."]);
    } finally {
      listLoading = false;
      if (queuedLoad !== null) {
        const next = queuedLoad;
        queuedLoad = null;
        loadLinks(next);
      }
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

  function showDialog() {
    if (typeof dialog.showModal === "function") {
      if (!dialog.open) dialog.showModal();
    } else {
      dialog.setAttribute("open", "");
    }
  }

  function showDetailError(message, token) {
    if (token !== detailRequest) return;
    const alert = document.createElement("div");
    alert.className = "alert";
    alert.setAttribute("role", "alert");
    alert.textContent = message;
    detailBody.replaceChildren(alert);
  }

  async function openStats(code) {
    const token = ++detailRequest;
    detailTitle.textContent = "İstatistik — " + code;
    detailBody.replaceChildren();
    const loading = document.createElement("p");
    loading.className = "note";
    loading.textContent = "Yükleniyor…";
    detailBody.appendChild(loading);
    showDialog();

    let res;
    try {
      res = await fetch("/api/links/" + encodeURIComponent(code) + "/stats", { cache: "no-store" });
    } catch (err) {
      showDetailError("İstatistik yüklenemedi. Sunucuya ulaşılamıyor.", token);
      return;
    }
    if (token !== detailRequest) return;
    if (!res.ok) {
      const messages = await parseErrorResponse(res);
      showDetailError(messages.join(" "), token);
      return;
    }
    let data;
    try {
      data = await res.json();
    } catch (err) {
      showDetailError("İstatistik okunamadı.", token);
      return;
    }
    if (token !== detailRequest) return;

    const total = Number(data.total) || 0;
    const daily = Array.isArray(data.daily) ? data.daily : [];

    const summary = document.createElement("p");
    summary.className = "stat-total";
    summary.append("Toplam tıklama: ");
    const totalStrong = document.createElement("strong");
    totalStrong.textContent = String(total);
    summary.appendChild(totalStrong);

    detailBody.replaceChildren(summary);

    if (daily.length === 0) {
      const empty = document.createElement("p");
      empty.className = "note";
      empty.textContent = "Bu linke henüz tıklanmadı.";
      detailBody.appendChild(empty);
      return;
    }

    const chart = document.createElement("div");
    chart.className = "chart";
    chart.setAttribute("role", "group");
    chart.setAttribute("aria-label", "Günlük tıklama grafiği, toplam " + total + " tıklama");

    let max = 1;
    for (const day of daily) max = Math.max(max, Number(day.count) || 0);

    for (const day of daily) {
      const count = Number(day.count) || 0;
      const dateLabel = formatDay(day.date);

      const row = document.createElement("div");
      row.className = "chart-row";
      row.title = dateLabel + ": " + count + " tıklama";

      const dateEl = document.createElement("span");
      dateEl.className = "chart-date";
      dateEl.textContent = dateLabel;

      const track = document.createElement("div");
      track.className = "chart-track";
      const bar = document.createElement("div");
      bar.className = "chart-bar";
      bar.style.width = ((count / max) * 100).toFixed(1) + "%";
      track.appendChild(bar);

      const countEl = document.createElement("span");
      countEl.className = "chart-count";
      countEl.textContent = String(count);

      row.append(dateEl, track, countEl);
      chart.appendChild(row);
    }

    detailBody.appendChild(chart);
  }

  function openQr(code) {
    const token = ++detailRequest;
    const shortUrl = shortUrlFor(code);
    detailTitle.textContent = "QR kod — " + code;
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
    note.textContent = "Bu kodu telefon kamerasıyla okutabilirsiniz.";

    detailBody.append(img, link, note);
    showDialog();
  }

  form.addEventListener("submit", async (event) => {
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
        expiresInput.focus();
        return;
      }
      payload.expires_days = days;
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
      loadLinks({ silent: true });
    } catch (err) {
      setAlert(formMsg, ["Sunucuya ulaşılamadı. Bağlantınızı kontrol edip tekrar deneyin."]);
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = oldLabel;
    }
  });

  copyBtn.addEventListener("click", async () => {
    if (!lastShort) return;
    const ok = await copyText(lastShort);
    copyMsg.textContent = ok
      ? "Kısa link kopyalandı."
      : "Kopyalanamadı; linki seçip elle kopyalayabilirsiniz.";
    window.clearTimeout(copyTimer);
    copyTimer = window.setTimeout(() => {
      copyMsg.textContent = "";
    }, 2500);
  });

  refreshBtn.addEventListener("click", () => loadLinks({ silent: false }));
  window.addEventListener("focus", () => loadLinks({ silent: true }));

  loadLinks({ silent: false });
})();
