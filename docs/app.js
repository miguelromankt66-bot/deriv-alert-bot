/* Astrotrading PWA — Radar, Alertas A+/A/B/C, Efectividad XX/100, Diario, Calculadora MT5 y Sonido/Vibración */

const STORAGE_JOURNAL_KEY = "astrotrading_journal_v1";
const STORAGE_SEEN_KEY = "astrotrading_seen_alerts_v1";
const STORAGE_SOUND_KEY = "astrotrading_sound_enabled_v1";
const STORAGE_BALANCE_KEY = "astrotrading_calc_balance_v1";
const STORAGE_PREFS_KEY = "astrotrading_prefs_v1";

const GRADE_RANK = { C: 0, B: 1, A: 2, "A+": 3 };

const GRADE_META = {
  "A+": {
    icon: "🏆",
    pill: "pill-emerald",
    fill: "score-fill-aplus",
    desc: "Modo Conservador: solo entradas A+ (82–100/100), menos volumen y máxima exigencia.",
  },
  A: {
    icon: "⭐",
    pill: "pill-cyan",
    fill: "score-fill-a",
    desc: "Modo Equilibrado: entradas A y A+ (68–100/100) con confirmación institucional.",
  },
  B: {
    icon: "🟡",
    pill: "pill-amber",
    fill: "score-fill-b",
    desc: "Modo Moderado: desde B hasta A+ (54–100/100), más oportunidades por día.",
  },
  C: {
    icon: "🟠",
    pill: "pill-orange",
    fill: "score-fill-c",
    desc: "Modo Agresivo: incluye C, B, A y A+ (40–100/100). Revisa siempre las notas de riesgo.",
  },
};

const MIN_LOT_BY_SYMBOL = {
  R_10: 0.5,
  R_25: 0.5,
  R_50: 4.0,
  R_75: 0.001,
  R_100: 0.5,
  "1HZ10V": 0.5,
  "1HZ25V": 0.005,
  "1HZ50V": 0.005,
  "1HZ75V": 0.05,
  "1HZ100V": 0.2,
  JD10: 0.01,
  JD25: 0.01,
  JD50: 0.01,
  JD75: 0.01,
  JD100: 0.01,
  stpRNG: 0.1,
  stpRNG2: 0.1,
  stpRNG3: 0.1,
  stpRNG4: 0.1,
  stpRNG5: 0.1,
  BOOM1000: 0.2,
  BOOM900: 0.2,
  BOOM600: 0.2,
  BOOM500: 0.2,
  BOOM300N: 1.0,
  CRASH1000: 0.2,
  CRASH900: 0.2,
  CRASH600: 0.2,
  CRASH500: 0.2,
  CRASH300N: 0.5,
};

const BIAS_ES = {
  BULLISH: "Alcista",
  BEARISH: "Bajista",
  NEUTRAL: "Lateral",
};

let dashboardData = null;
let currentFilter = "ALL";
let soundEnabled = localStorage.getItem(STORAGE_SOUND_KEY) === "true";
let audioCtx = null;

function loadPrefs() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_PREFS_KEY) || "null");
    if (saved && Array.isArray(saved.timeframes) && saved.timeframes.length && GRADE_META[saved.minGrade]) {
      return saved;
    }
  } catch {}
  return { timeframes: ["M15", "M30", "H1"], minGrade: "A+" };
}

let userPrefs = loadPrefs();

function savePrefs() {
  localStorage.setItem(STORAGE_PREFS_KEY, JSON.stringify(userPrefs));
}

function alertMatchesPrefs(alertObj) {
  const tfOk = userPrefs.timeframes.includes(alertObj.timeframe);
  const gRank = GRADE_RANK[alertObj.grade] ?? 0;
  const minRank = GRADE_RANK[userPrefs.minGrade] ?? 3;
  return tfOk && gRank >= minRank;
}

// --- Utilidades ---
function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => el.classList.add("hidden"), 2600);
}

function copyText(text, label) {
  if (!text && text !== 0) return;
  navigator.clipboard?.writeText(String(text))
    .then(() => showToast(`Copiado ${label}: ${text}`))
    .catch(() => showToast(`${label}: ${text}`));
}

function timeAgo(isoStr) {
  if (!isoStr) return "sin datos";
  const diffMin = Math.max(0, Math.round((Date.now() - new Date(isoStr).getTime()) / 60000));
  if (diffMin < 1) return "hace menos de 1 min";
  if (diffMin < 60) return `hace ${diffMin} min`;
  const hrs = Math.floor(diffMin / 60);
  const mins = diffMin % 60;
  return `hace ${hrs}h ${mins}m`;
}

function fmtPrice(val) {
  const num = Number(val);
  if (!Number.isFinite(num)) return "—";
  return Math.abs(num) >= 1000 ? num.toFixed(2) : num.toFixed(3);
}

// --- Sonido y Vibración ---
function ensureAudioContext() {
  const Ctx = window.AudioContext || window.webkitAudioContext;
  if (!Ctx) return null;
  if (!audioCtx) audioCtx = new Ctx();
  if (audioCtx.state === "suspended") audioCtx.resume();
  return audioCtx;
}

function playAlertTone(direction = "BUY") {
  const ctx = ensureAudioContext();
  if (!ctx) return;

  const notes = direction === "SELL"
    ? [784, 659.25, 523.25]
    : [523.25, 659.25, 783.99, 1046.5];

  const now = ctx.currentTime;
  notes.forEach((freq, i) => {
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "triangle";
    osc.frequency.setValueAtTime(freq, now + i * 0.11);

    gain.gain.setValueAtTime(0.001, now + i * 0.11);
    gain.gain.exponentialRampToValueAtTime(0.28, now + i * 0.11 + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.001, now + i * 0.11 + 0.24);

    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now + i * 0.11);
    osc.stop(now + i * 0.11 + 0.26);
  });
}

function triggerVibration() {
  if (navigator.vibrate) {
    navigator.vibrate([240, 110, 240, 110, 420]);
  }
}

async function sendBrowserNotification(title, body) {
  if (!("Notification" in window) || Notification.permission !== "granted") return;
  try {
    const reg = await navigator.serviceWorker?.getRegistration();
    if (reg && reg.showNotification) {
      await reg.showNotification(title, {
        body,
        icon: "./icons/icon-192.png",
        badge: "./icons/icon-192.png",
        vibrate: [240, 110, 240, 110, 420],
        tag: "astrotrading-alert",
        renotify: true,
      });
    } else {
      new Notification(title, { body, icon: "./icons/icon-192.png" });
    }
  } catch (err) {
    console.warn("Notification error:", err);
  }
}

function fireMobileAlert(alertObj, isTest = false) {
  if (soundEnabled || isTest) {
    playAlertTone(alertObj.direction || "BUY");
    triggerVibration();
  }
  const dir = alertObj.direction === "SELL" ? "VENTA" : "COMPRA";
  const title = isTest
    ? "🔊 Prueba Astrotrading — Sonido y Vibración OK"
    : `${alertObj.direction === "SELL" ? "🔴" : "🟢"} ${dir} ${alertObj.symbol_name} (${alertObj.timeframe})`;
  const body = isTest
    ? `Filtro activo: desde ${userPrefs.minGrade} en ${userPrefs.timeframes.join(", ")}.`
    : `Grado ${alertObj.grade} (${alertObj.quality_score}/100) | Entrada ${alertObj.entry} | SL ${alertObj.stop_loss} | TP1 ${alertObj.take_profit_1}`;
  sendBrowserNotification(title, body);
}

async function toggleSound(forceOn = false) {
  soundEnabled = forceOn ? true : !soundEnabled;
  localStorage.setItem(STORAGE_SOUND_KEY, String(soundEnabled));

  if (soundEnabled) {
    ensureAudioContext();
    if ("Notification" in window && Notification.permission === "default") {
      try {
        await Notification.requestPermission();
      } catch (_) {}
    }
    playAlertTone("BUY");
    triggerVibration();
    showToast("🔊 Sonido y vibración activados");
  } else {
    showToast("🔕 Sonido desactivado en la app");
  }
  updateSoundUI();
}

function updateSoundUI() {
  const btn = document.getElementById("btn-sound");
  const icon = document.getElementById("sound-icon");
  const banner = document.getElementById("alert-banner");
  icon.textContent = soundEnabled ? "🔊" : "🔕";
  btn.classList.toggle("active-sound", soundEnabled);
  banner.classList.toggle("hidden", soundEnabled);
}

function updatePrefsUI() {
  document.querySelectorAll("#tf-prefs .chip").forEach((btn) => {
    btn.classList.toggle("active", userPrefs.timeframes.includes(btn.dataset.tf));
  });

  const tfAlerts = (dashboardData?.alerts || []).filter((a) =>
    userPrefs.timeframes.includes(a.timeframe)
  );
  const labels = {
    "A+": "🏆 Solo A+",
    A: "⭐ Desde A",
    B: "🟡 Desde B",
    C: "🟠 Desde C",
  };
  document.querySelectorAll("#grade-prefs .chip").forEach((btn) => {
    const g = btn.dataset.grade;
    btn.classList.toggle("active", g === userPrefs.minGrade);
    if (dashboardData) {
      const minR = GRADE_RANK[g] ?? 0;
      const count = tfAlerts.filter((a) => (GRADE_RANK[a.grade] ?? -1) >= minR).length;
      btn.textContent = `${labels[g]} (${count})`;
    } else {
      btn.textContent = labels[g];
    }
  });

  const meta = GRADE_META[userPrefs.minGrade] || GRADE_META["A+"];
  document.getElementById("prefs-summary").textContent =
    `${meta.desc} · TFs: ${userPrefs.timeframes.join(", ")}`;
  document.getElementById("alerts-heading").textContent =
    `Alertas (desde ${userPrefs.minGrade})`;
}

// --- Diario (localStorage) ---
function loadJournal() {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_JOURNAL_KEY) || "[]");
  } catch {
    return [];
  }
}

function saveJournal(entries) {
  localStorage.setItem(STORAGE_JOURNAL_KEY, JSON.stringify(entries));
}

function findJournalByAlertId(alertId) {
  return loadJournal().find((e) => e.id === alertId);
}

function upsertJournalEntry(entry) {
  const list = loadJournal();
  const idx = list.findIndex((e) => e.id === entry.id);
  if (idx >= 0) {
    list[idx] = entry;
  } else {
    list.unshift(entry);
  }
  saveJournal(list);
  renderJournal();
  if (dashboardData) refreshViews();
}

function deleteJournalEntry(id) {
  const list = loadJournal().filter((e) => e.id !== id);
  saveJournal(list);
  renderJournal();
  if (dashboardData) refreshViews();
}

// --- Carga y refresco ---
function refreshViews() {
  if (!dashboardData) return;
  updatePrefsUI();
  const allAlerts = dashboardData.alerts || [];
  const filteredAlerts = allAlerts.filter(alertMatchesPrefs);

  document.getElementById("kpi-symbols").textContent = dashboardData.summary?.total_symbols ?? (dashboardData.radar?.length || 0);
  const warmingSymbols = (dashboardData.radar || []).filter((item) =>
    item.timeframes.some((t) => userPrefs.timeframes.includes(t.timeframe) && t.status === "WARMING")
  ).length;
  document.getElementById("kpi-warming").textContent = warmingSymbols;
  document.getElementById("kpi-alerts").textContent = filteredAlerts.length;

  const badge = document.getElementById("nav-alerts-badge");
  badge.textContent = filteredAlerts.length;
  badge.classList.toggle("hidden", filteredAlerts.length === 0);

  renderRadar(dashboardData.radar || []);
  renderAlerts(filteredAlerts, allAlerts.length);
}

async function fetchDashboard(manual = false) {
  const statusEl = document.getElementById("sync-status");
  if (manual) statusEl.textContent = "Actualizando radar...";
  try {
    const resp = await fetch(`./data/dashboard.json?t=${Date.now()}`, { cache: "no-store" });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    dashboardData = data;

    statusEl.textContent = `Actualizado ${timeAgo(data.updated_at_utc)} · ${data.model_version || "v4.5"}`;
    checkNewAlertsForNotification(data.alerts || []);
    refreshViews();
    if (manual) showToast("Radar actualizado");
  } catch (err) {
    statusEl.textContent = "Esperando primer escaneo del bot...";
    console.warn("Dashboard load error:", err);
  }
}

function checkNewAlertsForNotification(alerts) {
  if (!alerts.length) return;
  let seen = [];
  try {
    seen = JSON.parse(localStorage.getItem(STORAGE_SEEN_KEY) || "[]");
  } catch {
    seen = [];
  }
  const seenSet = new Set(seen);

  if (seen.length === 0) {
    localStorage.setItem(STORAGE_SEEN_KEY, JSON.stringify(alerts.map((a) => a.id)));
    return;
  }

  const brandNew = alerts.filter((a) => !seenSet.has(a.id) && alertMatchesPrefs(a));
  if (brandNew.length > 0) {
    fireMobileAlert(brandNew[0], false);
    showToast(`🔔 Nueva alerta ${brandNew[0].grade} (${brandNew[0].quality_score}/100): ${brandNew[0].symbol_name} ${brandNew[0].timeframe}`);
  }
  localStorage.setItem(STORAGE_SEEN_KEY, JSON.stringify(alerts.map((a) => a.id)));
}

// --- Render Radar ---
function biasPill(label, bias) {
  const cls = bias === "BULLISH" ? "pill-emerald" : bias === "BEARISH" ? "pill-rose" : "";
  const arrow = bias === "BULLISH" ? "▲" : bias === "BEARISH" ? "▼" : "●";
  return `<span class="pill ${cls}">${label} ${arrow} ${BIAS_ES[bias] || bias}</span>`;
}

function renderRadar(items) {
  const container = document.getElementById("radar-list");
  const minRank = GRADE_RANK[userPrefs.minGrade] ?? 3;

  const isActiveTf = (t) => {
    if (!userPrefs.timeframes.includes(t.timeframe)) return false;
    if (t.grade && (GRADE_RANK[t.grade] ?? -1) >= minRank) return true;
    return false;
  };

  let filtered = items;
  if (currentFilter === "WARMING") {
    filtered = items.filter((item) =>
      item.timeframes.some((t) =>
        userPrefs.timeframes.includes(t.timeframe) && (t.status === "WARMING" || isActiveTf(t))
      )
    );
  } else if (currentFilter === "VOLATILITY") {
    filtered = items.filter((item) => item.profile === "VOLATILITY");
  } else if (currentFilter === "STEP") {
    filtered = items.filter((item) => item.profile === "STEP");
  } else if (currentFilter === "JUMP") {
    filtered = items.filter((item) => item.profile === "JUMP");
  } else if (currentFilter === "BOOM_CRASH") {
    filtered = items.filter((item) => item.profile === "BOOM" || item.profile === "CRASH");
  }

  const rank = (item) => {
    if (item.timeframes.some(isActiveTf)) return 0;
    if (item.timeframes.some((t) => userPrefs.timeframes.includes(t.timeframe) && t.status === "WARMING")) return 1;
    return 2;
  };
  filtered = [...filtered].sort((a, b) => rank(a) - rank(b));

  if (!filtered.length) {
    container.innerHTML = `<div class="card empty-state">No hay índices en esta categoría con los filtros actuales.</div>`;
    return;
  }

  container.innerHTML = filtered.map((item) => {
    const visibleTfs = item.timeframes.filter((t) => userPrefs.timeframes.includes(t.timeframe));
    const hasSignal = visibleTfs.some(isActiveTf);
    const hasWarming = visibleTfs.some((t) => t.status === "WARMING");
    const cardCls = hasSignal ? "card card-signal" : hasWarming ? "card card-warming" : "card";
    const profileTag = item.profile === "BOOM"
      ? `<span class="pill pill-emerald">⚡ Boom (BUY)</span>`
      : item.profile === "CRASH"
      ? `<span class="pill pill-rose">⚡ Crash (SELL)</span>`
      : item.profile === "STEP"
      ? `<span class="pill pill-cyan">🪜 Step</span>`
      : item.profile === "JUMP"
      ? `<span class="pill pill-amber">🦘 Jump</span>`
      : `<span class="pill pill-cyan">📈 Volatility</span>`;

    const tfHtml = visibleTfs.map((tf) => {
      const meetsGrade = tf.grade && (GRADE_RANK[tf.grade] ?? -1) >= minRank;
      const boxCls = meetsGrade ? "tf-box tf-signal" : tf.status === "WARMING" ? "tf-box tf-warming" : "tf-box";
      const gMeta = tf.grade ? (GRADE_META[tf.grade] || GRADE_META["B"]) : null;

      const statusBadge = meetsGrade
        ? `<span class="text-emerald">${gMeta.icon} ${escapeHtml(tf.grade)} · ${tf.quality_score}/100</span>`
        : tf.grade
        ? `<span class="text-amber">${escapeHtml(tf.grade)} (${tf.quality_score}/100)</span>`
        : tf.status === "WARMING"
        ? `<span class="text-amber">🔥 ${Math.max(tf.buy_hits, tf.sell_hits)}/4</span>`
        : `<span>${Math.max(tf.buy_hits, tf.sell_hits)}/4</span>`;

      let detail = "Sin zona activa";
      if (meetsGrade) {
        detail = `${tf.dominant_dir === "BUY" ? "COMPRA" : "VENTA"} lista (${Math.max(tf.buy_hits, tf.sell_hits)} confl.)`;
      } else if (tf.grade) {
        detail = `Grado ${tf.grade} (debajo de tu filtro ${userPrefs.minGrade})`;
      } else if (tf.status === "WARMING") {
        detail = "En zona · falta vela de rechazo";
      } else if (tf.rejection_reason) {
        detail = tf.rejection_reason;
      } else if (tf.hits_labels && tf.hits_labels.length) {
        detail = tf.hits_labels.join(" + ");
      }

      const clickableAttr = meetsGrade && tf.signal_id ? `data-jump-alert="${escapeHtml(tf.signal_id)}"` : "";
      const clickCls = meetsGrade && tf.signal_id ? " tf-clickable" : "";

      return `
        <div class="${boxCls}${clickCls}" ${clickableAttr}>
          <div class="tf-top">
            <span>${escapeHtml(tf.timeframe)}</span>
            ${statusBadge}
          </div>
          <div class="tf-detail">${escapeHtml(detail)}${meetsGrade && tf.signal_id ? " · Toca para ver" : ""}</div>
        </div>
      `;
    }).join("");

    return `
      <article class="${cardCls}">
        <div class="card-header">
          <div>
            <div class="symbol-title">${escapeHtml(item.name)} ${profileTag}</div>
            <div class="meta-row">
              ${biasPill("H4", item.h4_bias)}
              ${biasPill("H1", item.h1_bias)}
            </div>
          </div>
          <div class="price-tag">${fmtPrice(item.price)}</div>
        </div>
        <div class="tf-grid" style="grid-template-columns: repeat(${Math.max(1, visibleTfs.length)}, 1fr)">${tfHtml}</div>
      </article>
    `;
  }).join("");
}

// --- Render Alertas ---
function renderAlerts(alerts, totalStored = 0) {
  const container = document.getElementById("alerts-list");
  if (!alerts.length) {
    const extra = totalStored > 0
      ? `<br /><br />Hay <strong>${totalStored}</strong> alerta(s) en otros grados/temporalidades. Prueba bajar temporalmente el filtro a <strong>Desde A</strong> o <strong>Desde B</strong> arriba.`
      : "";
    container.innerHTML = `
      <div class="card empty-state">
        No hay alertas con tu filtro actual (<strong>desde ${escapeHtml(userPrefs.minGrade)}</strong> en <strong>${escapeHtml(userPrefs.timeframes.join(", "))}</strong>).${extra}
      </div>
    `;
    return;
  }

  container.innerHTML = alerts.map((a) => {
    const isBuy = a.direction === "BUY";
    const dirBadge = isBuy
      ? `<span class="pill pill-emerald">🟢 COMPRA</span>`
      : `<span class="pill pill-rose">🔴 VENTA</span>`;
    const gMeta = GRADE_META[a.grade] || GRADE_META["B"];
    const logged = findJournalByAlertId(a.id);
    const loggedTag = logged
      ? `<span class="pill ${logged.outcome === "WIN" ? "pill-emerald" : logged.outcome === "LOSS" ? "pill-rose" : "pill-amber"}">Diario: ${logged.outcome} (${logged.r >= 0 ? "+" : ""}${logged.r}R)</span>`
      : "";

    const confluences = (a.confluences || [])
      .map((c) => `<li><strong>${escapeHtml(c.label)}:</strong> ${escapeHtml(c.detail)}</li>`)
      .join("");

    const riskNotesHtml = (a.risk_notes && a.risk_notes.length)
      ? `<div class="risk-note-box">⚠️ <strong>Nota de riesgo (Grado ${escapeHtml(a.grade)}):</strong> ${escapeHtml(a.risk_notes.join(" · "))}</div>`
      : "";

    const chartHtml = a.chart_path
      ? `<img src="./${escapeHtml(a.chart_path)}" alt="Gráfico ${escapeHtml(a.symbol_name)}" class="alert-chart-thumb" data-zoom-src="./${escapeHtml(a.chart_path)}" data-zoom-title="${escapeHtml(a.symbol_name)} (${escapeHtml(a.timeframe)}) — Grado ${escapeHtml(a.grade)} (${a.quality_score}/100)" loading="lazy" />`
      : "";

    return `
      <article id="alert-card-${escapeHtml(a.id)}" class="card ${a.grade === "A+" ? "card-signal" : "card-warming"}">
        <div class="card-header">
          <div>
            <div class="symbol-title">${escapeHtml(a.symbol_name)} (${escapeHtml(a.timeframe)})</div>
            <div class="meta-row">
              ${dirBadge}
              <span class="pill ${gMeta.pill}">${gMeta.icon} Grado ${escapeHtml(a.grade)}</span>
              <span class="pill pill-cyan">R:R 1:${a.risk_reward}</span>
              ${loggedTag}
            </div>
          </div>
          <span class="pill">${timeAgo(a.timestamp_utc)}</span>
        </div>

        <div class="score-meter">
          <div class="score-meter-top">
            <span>Efectividad / Calidad del setup</span>
            <strong>${a.quality_score}/100 (${(a.confluences || []).length} confluencias)</strong>
          </div>
          <div class="score-track">
            <div class="score-fill ${gMeta.fill}" style="width: ${Math.min(100, Math.max(10, a.quality_score))}%"></div>
          </div>
        </div>

        ${riskNotesHtml}
        ${chartHtml}

        <ul class="confluences-ul">
          ${confluences}
          ${a.confirmation ? `<li><strong>🕯️ Confirmación:</strong> ${escapeHtml(a.confirmation)}</li>` : ""}
        </ul>

        <div class="levels-grid">
          <div class="level-box">
            <div><span>Entrada</span><strong>${fmtPrice(a.entry)}</strong></div>
            <button class="copy-mini" data-copy="${fmtPrice(a.entry)}" data-label="Entrada">Copiar</button>
          </div>
          <div class="level-box">
            <div><span>Stop Loss</span><strong class="text-rose">${fmtPrice(a.stop_loss)}</strong></div>
            <button class="copy-mini" data-copy="${fmtPrice(a.stop_loss)}" data-label="SL">Copiar</button>
          </div>
          <div class="level-box">
            <div><span>TP1 óptimo (1:${a.risk_reward})</span><strong class="text-emerald">${fmtPrice(a.take_profit_1)}</strong></div>
            <button class="copy-mini" data-copy="${fmtPrice(a.take_profit_1)}" data-label="TP1">Copiar</button>
          </div>
          <div class="level-box">
            <div><span>🎯 TP2 extendido</span><strong class="text-amber">${fmtPrice(a.take_profit_2)}</strong></div>
            <button class="copy-mini" data-copy="${fmtPrice(a.take_profit_2)}" data-label="TP2">Copiar</button>
          </div>
        </div>

        <div class="action-row">
          <button class="btn btn-primary btn-xs" data-calc-alert="${escapeHtml(a.id)}">🧮 Calcular Riesgo</button>
          <button class="btn btn-win btn-xs" data-log-alert="${escapeHtml(a.id)}" data-outcome="WIN">✅ Ganada</button>
          <button class="btn btn-loss btn-xs" data-log-alert="${escapeHtml(a.id)}" data-outcome="LOSS">❌ Perdida</button>
          <button class="btn btn-be btn-xs" data-log-alert="${escapeHtml(a.id)}" data-outcome="BE">⚖️ BE</button>
        </div>
      </article>
    `;
  }).join("");
}

// --- Render Diario & Estadísticas ---
function renderJournal() {
  const entries = loadJournal();
  const wins = entries.filter((e) => e.outcome === "WIN").length;
  const losses = entries.filter((e) => e.outcome === "LOSS").length;
  const bes = entries.filter((e) => e.outcome === "BE").length;
  const closed = wins + losses;
  const wr = closed > 0 ? ((wins / closed) * 100).toFixed(1) : "0.0";
  const netR = entries.reduce((acc, e) => acc + (Number(e.r) || 0), 0);
  const netUsd = entries.reduce((acc, e) => acc + (Number(e.usd) || 0), 0);

  document.getElementById("stat-winrate").textContent = `${wr}%`;
  document.getElementById("stat-wlb").textContent = `${wins}W · ${losses}L · ${bes}BE`;

  const netREl = document.getElementById("stat-net-r");
  netREl.textContent = `${netR >= 0 ? "+" : ""}${netR.toFixed(2)}R`;
  netREl.className = netR >= 0 ? "text-emerald" : "text-rose";
  document.getElementById("stat-net-usd").textContent = `${netUsd >= 0 ? "+" : ""}$${netUsd.toFixed(2)} registrados`;

  const bySymbol = {};
  for (const e of entries) {
    if (e.outcome === "SKIP") continue;
    const key = e.symbol || "Otro";
    if (!bySymbol[key]) bySymbol[key] = { w: 0, l: 0, r: 0 };
    if (e.outcome === "WIN") bySymbol[key].w += 1;
    if (e.outcome === "LOSS") bySymbol[key].l += 1;
    bySymbol[key].r += Number(e.r) || 0;
  }

  const symRows = Object.entries(bySymbol).sort((a, b) => b[1].r - a[1].r);
  const statTable = document.getElementById("stat-by-symbol");
  statTable.innerHTML = symRows.length
    ? symRows.map(([sym, s]) => {
        const c = s.w + s.l;
        const p = c ? Math.round((s.w / c) * 100) : 0;
        return `
          <div class="stat-row">
            <strong>${escapeHtml(sym)}</strong>
            <span>${s.w}W / ${s.l}L (${p}%)</span>
            <strong class="${s.r >= 0 ? "text-emerald" : "text-rose"}">${s.r >= 0 ? "+" : ""}${s.r.toFixed(2)}R</strong>
          </div>
        `;
      }).join("")
    : `<p class="muted-text">Marca tus operaciones desde la pestaña Alertas para ver qué índices te dan más ganancias.</p>`;

  const listEl = document.getElementById("journal-entries");
  listEl.innerHTML = entries.length
    ? entries.map((e) => {
        const color = e.outcome === "WIN" ? "text-emerald" : e.outcome === "LOSS" ? "text-rose" : "text-amber";
        return `
          <div class="journal-item">
            <div>
              <strong>${escapeHtml(e.symbol)} (${escapeHtml(e.timeframe)}) · ${e.direction === "SELL" ? "VENTA" : "COMPRA"}</strong>
              <small>${escapeHtml(e.date || "")}${e.note ? " — " + escapeHtml(e.note) : ""}</small>
            </div>
            <div style="text-align:right">
              <strong class="${color}">${e.outcome} (${Number(e.r) >= 0 ? "+" : ""}${Number(e.r).toFixed(1)}R)</strong>
              <button class="copy-mini" data-del-journal="${escapeHtml(e.id)}" style="margin-top:4px">Borrar</button>
            </div>
          </div>
        `;
      }).join("")
    : `<div class="empty-state">Todavía no has registrado operaciones.</div>`;
}

// --- Calculadora de Riesgo MT5 ---
function recalcRisk() {
  const balance = parseFloat(document.getElementById("calc-balance").value) || 0;
  const riskPct = parseFloat(document.getElementById("calc-risk-pct").value) || 0;
  const symbol = document.getElementById("calc-symbol").value;
  const pointVal = parseFloat(document.getElementById("calc-point-val").value) || 1;
  const entry = parseFloat(document.getElementById("calc-entry").value);
  const sl = parseFloat(document.getElementById("calc-sl").value);
  const tp = parseFloat(document.getElementById("calc-tp").value);

  localStorage.setItem(STORAGE_BALANCE_KEY, String(balance));

  const riskUsd = balance * (riskPct / 100);
  document.getElementById("out-risk-usd").textContent = `$${riskUsd.toFixed(2)}`;

  if (!Number.isFinite(entry) || !Number.isFinite(sl) || entry === sl) {
    document.getElementById("out-lots").textContent = "—";
    document.getElementById("out-sl-pts").textContent = "—";
    document.getElementById("out-rr").textContent = "—";
    document.getElementById("out-tp-usd").textContent = "—";
    document.getElementById("out-be").textContent = "—";
    return;
  }

  const slDist = Math.abs(entry - sl);
  const rawLots = riskUsd / (slDist * pointVal);
  const minLot = MIN_LOT_BY_SYMBOL[symbol] || 0.01;
  const decimals = minLot < 0.01 ? 3 : 2;
  const lotsDisplay = rawLots.toFixed(decimals);

  document.getElementById("out-lots").textContent = `${lotsDisplay} lotes`;
  document.getElementById("out-sl-pts").textContent = `${slDist.toFixed(2)} pts`;

  const noteEl = document.getElementById("out-lot-note");
  if (rawLots < minLot) {
    const minRiskUsd = minLot * slDist * pointVal;
    noteEl.textContent = `⚠️ Menor al mínimo (${minLot}). Con ${minLot} lotes arriesgarías ~$${minRiskUsd.toFixed(2)}.`;
  } else {
    noteEl.textContent = `✅ Dentro del rango (mínimo aprox. ${minLot} lotes en Deriv MT5).`;
  }

  const isBuy = entry > sl;
  const bePrice = isBuy ? entry + slDist : entry - slDist;
  document.getElementById("out-be").textContent = bePrice.toFixed(2);

  if (Number.isFinite(tp)) {
    const tpDist = Math.abs(tp - entry);
    const rr = tpDist / slDist;
    document.getElementById("out-rr").textContent = `1:${rr.toFixed(2)}`;
    document.getElementById("out-tp-usd").textContent = `+$${(riskUsd * rr).toFixed(2)}`;
  } else {
    document.getElementById("out-rr").textContent = "—";
    document.getElementById("out-tp-usd").textContent = "—";
  }
}

function openCalcWithAlert(alertObj) {
  const sel = document.getElementById("calc-symbol");
  if ([...sel.options].some((o) => o.value === alertObj.symbol)) {
    sel.value = alertObj.symbol;
  }
  document.getElementById("calc-entry").value = alertObj.entry;
  document.getElementById("calc-sl").value = alertObj.stop_loss;
  document.getElementById("calc-tp").value = alertObj.take_profit_1;
  recalcRisk();
  switchTab("calc");
  showToast(`Cargado ${alertObj.symbol_name} en calculadora`);
}

function switchTab(tabName) {
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
  document.querySelectorAll(".nav-item").forEach((b) => b.classList.remove("active"));
  document.getElementById(`tab-${tabName}`)?.classList.add("active");
  document.querySelector(`.nav-item[data-tab="${tabName}"]`)?.classList.add("active");
  // Mostrar filtros de temporalidad/riesgo solo en Radar y Alertas para dar más espacio en Diario/Calculadora
  const showPrefs = tabName === "radar" || tabName === "alerts";
  document.getElementById("prefs-card")?.classList.toggle("hidden", !showPrefs);
}

function openJournalModal(prefill = null) {
  document.getElementById("jf-id").value = prefill?.id || `manual_${Date.now()}`;
  document.getElementById("jf-symbol").value = prefill?.symbol_name || "";
  document.getElementById("jf-tf").value = prefill?.timeframe || "H1";
  document.getElementById("jf-dir").value = prefill?.direction || "BUY";
  document.getElementById("jf-outcome").value = prefill?.outcome || "WIN";
  const defaultR = prefill?.outcome === "LOSS" ? -1.0 : prefill?.outcome === "BE" ? 0.0 : (prefill?.risk_reward || 1.8);
  document.getElementById("jf-r").value = defaultR;
  document.getElementById("jf-usd").value = "";
  document.getElementById("jf-note").value = "";
  document.getElementById("journal-modal").classList.remove("hidden");
}

// --- Inicialización ---
function init() {
  const savedBal = localStorage.getItem(STORAGE_BALANCE_KEY);
  if (savedBal) document.getElementById("calc-balance").value = savedBal;

  updateSoundUI();
  updatePrefsUI();
  renderJournal();
  recalcRisk();

  // Preferencias: Temporalidades (M15, M30, H1)
  document.querySelectorAll("#tf-prefs .chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      const tf = btn.dataset.tf;
      if (userPrefs.timeframes.includes(tf)) {
        if (userPrefs.timeframes.length === 1) {
          showToast("Deja al menos 1 temporalidad activa");
          return;
        }
        userPrefs.timeframes = userPrefs.timeframes.filter((x) => x !== tf);
      } else {
        userPrefs.timeframes = ["M15", "M30", "H1"].filter(
          (x) => x === tf || userPrefs.timeframes.includes(x)
        );
      }
      savePrefs();
      updatePrefsUI();
      refreshViews();
    });
  });

  // Preferencias: Nivel de Riesgo / Grado mínimo (A+, A, B, C)
  document.querySelectorAll("#grade-prefs .chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      userPrefs.minGrade = btn.dataset.grade;
      savePrefs();
      updatePrefsUI();
      refreshViews();
      showToast(`Filtro de riesgo: desde Grado ${userPrefs.minGrade}`);
    });
  });

  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  document.querySelectorAll("#radar-filters .chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      document.querySelectorAll("#radar-filters .chip").forEach((c) => c.classList.remove("active"));
      chip.classList.add("active");
      currentFilter = chip.dataset.filter;
      refreshViews();
    });
  });

  document.getElementById("btn-sound").addEventListener("click", () => toggleSound(false));
  document.getElementById("btn-enable-alerts").addEventListener("click", () => toggleSound(true));
  document.getElementById("btn-test-sound").addEventListener("click", () => fireMobileAlert({ direction: "BUY" }, true));
  document.getElementById("btn-test-alert-tab").addEventListener("click", () => fireMobileAlert({ direction: "BUY" }, true));
  document.getElementById("btn-refresh").addEventListener("click", () => fetchDashboard(true));

  document.querySelectorAll(".quick-pcts .chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      document.querySelectorAll(".quick-pcts .chip").forEach((c) => c.classList.remove("active"));
      chip.classList.add("active");
      document.getElementById("calc-risk-pct").value = chip.dataset.risk;
      recalcRisk();
    });
  });

  ["calc-balance", "calc-risk-pct", "calc-symbol", "calc-point-val", "calc-entry", "calc-sl", "calc-tp"].forEach((id) => {
    document.getElementById(id).addEventListener("input", recalcRisk);
  });

  document.getElementById("btn-copy-be").addEventListener("click", () => {
    copyText(document.getElementById("out-be").textContent, "Breakeven 1:1");
  });

  document.body.addEventListener("click", (e) => {
    const jumpBox = e.target.closest("[data-jump-alert]");
    if (jumpBox) {
      const targetId = jumpBox.dataset.jumpAlert;
      switchTab("alerts");
      setTimeout(() => {
        const card = document.getElementById(`alert-card-${targetId}`);
        if (card) {
          card.scrollIntoView({ behavior: "smooth", block: "center" });
          card.classList.remove("card-flash");
          void card.offsetWidth;
          card.classList.add("card-flash");
        }
      }, 60);
      return;
    }

    const copyBtn = e.target.closest("[data-copy]");
    if (copyBtn) {
      copyText(copyBtn.dataset.copy, copyBtn.dataset.label || "Valor");
      return;
    }

    const zoomImg = e.target.closest("[data-zoom-src]");
    if (zoomImg) {
      document.getElementById("modal-img").src = zoomImg.dataset.zoomSrc;
      document.getElementById("modal-title").textContent = zoomImg.dataset.zoomTitle || "Gráfico";
      document.getElementById("chart-modal").classList.remove("hidden");
      return;
    }

    const calcBtn = e.target.closest("[data-calc-alert]");
    if (calcBtn && dashboardData) {
      const alertObj = (dashboardData.alerts || []).find((a) => a.id === calcBtn.dataset.calcAlert);
      if (alertObj) openCalcWithAlert(alertObj);
      return;
    }

    const logBtn = e.target.closest("[data-log-alert]");
    if (logBtn && dashboardData) {
      const alertObj = (dashboardData.alerts || []).find((a) => a.id === logBtn.dataset.logAlert);
      if (alertObj) openJournalModal({ ...alertObj, outcome: logBtn.dataset.outcome });
      return;
    }

    const delBtn = e.target.closest("[data-del-journal]");
    if (delBtn) {
      deleteJournalEntry(delBtn.dataset.delJournal);
      showToast("Entrada eliminada");
    }
  });

  const closeChart = () => document.getElementById("chart-modal").classList.add("hidden");
  document.getElementById("modal-close-btn").addEventListener("click", closeChart);
  document.getElementById("modal-close-bg").addEventListener("click", closeChart);

  const closeJModal = () => document.getElementById("journal-modal").classList.add("hidden");
  document.getElementById("jmodal-close-btn").addEventListener("click", closeJModal);
  document.getElementById("jmodal-close-bg").addEventListener("click", closeJModal);

  document.getElementById("btn-add-manual-trade").addEventListener("click", () => openJournalModal());

  document.getElementById("journal-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const outcome = document.getElementById("jf-outcome").value;
    let rVal = parseFloat(document.getElementById("jf-r").value);
    if (!Number.isFinite(rVal)) rVal = outcome === "LOSS" ? -1 : outcome === "BE" ? 0 : 1.8;
    if (outcome === "LOSS" && rVal > 0) rVal = -rVal;

    upsertJournalEntry({
      id: document.getElementById("jf-id").value,
      symbol: document.getElementById("jf-symbol").value.trim(),
      timeframe: document.getElementById("jf-tf").value,
      direction: document.getElementById("jf-dir").value,
      outcome,
      r: rVal,
      usd: parseFloat(document.getElementById("jf-usd").value) || 0,
      note: document.getElementById("jf-note").value.trim(),
      date: new Date().toLocaleString("es-ES", { dateStyle: "short", timeStyle: "short" }),
    });
    closeJModal();
    showToast("Operación guardada en tu diario");
  });

  document.getElementById("btn-export-journal").addEventListener("click", () => {
    const blob = new Blob([JSON.stringify(loadJournal(), null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `astrotrading_diario_${new Date().toISOString().slice(0, 10)}.json`;
    a.click();
    showToast("Respaldo descargado");
  });

  document.getElementById("input-import-journal").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const parsed = JSON.parse(await file.text());
      if (!Array.isArray(parsed)) throw new Error("Formato inválido");
      saveJournal(parsed);
      renderJournal();
      showToast(`Diario importado (${parsed.length} registros)`);
    } catch {
      showToast("Error leyendo archivo JSON");
    }
    e.target.value = "";
  });

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("./sw.js").catch(() => {});
  }

  fetchDashboard(false);
  setInterval(() => fetchDashboard(false), 60000);
}

document.addEventListener("DOMContentLoaded", init);
