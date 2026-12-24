/* ==========================================================================
   US Stock Brief — Dedicated Interactive Frontend Controller (/us)
   ========================================================================== */

const usState = {
  mode: "auto",
  activeView: "overview",
  briefing: null,
  valueScreen: null,
  activeMoverTab: "mega_tech",
  activeValueTab: "garp_trend_picks",
  activeNewsTab: "all",
  newsQuery: "",
  watchlistCodes: new Set(),
  searchTimer: null,
  selectedSuggestionName: "",
  usColorMode: true, // true = Green Up / Red Down; false = Taiwan Red Up / Green Down
};

const US_VALID_VIEWS = ["overview", "value", "news"];
const $ = (id) => document.getElementById(id);

function showToast(msg, duration = 2600) {
  const el = $("toast");
  if (!el) return;
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => el.classList.remove("show"), duration);
}

function setLoading(flag) {
  $("loadingBar")?.classList.toggle("active", flag);
}

function switchUsPrimaryView(view, { updateHash = true, scrollTop = false } = {}) {
  const target = US_VALID_VIEWS.includes(view) ? view : "overview";
  usState.activeView = target;

  document.querySelectorAll("#usPrimaryViewNav .subnav-btn").forEach((btn) => {
    const isAct = btn.dataset.view === target;
    btn.classList.toggle("active", isAct);
    btn.setAttribute("aria-selected", isAct ? "true" : "false");
  });

  US_VALID_VIEWS.forEach((v) => {
    $(`us-view-${v}`)?.classList.toggle("active", v === target);
  });

  if (updateHash && window.location.hash !== `#${target}`) {
    history.replaceState(null, "", `#${target}`);
  }
  if (scrollTop) {
    window.scrollTo({ top: 0, behavior: "instant" });
  }
}

function clsSign(v) {
  if (v > 0) return "up";
  if (v < 0) return "down";
  return "flat";
}

function fmtNum(v, d = 2) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "--";
  return Number(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
}

function fmtSigned(v, d = 2, suffix = "") {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "--";
  const n = Number(v);
  return `${n > 0 ? "+" : ""}${fmtNum(n, d)}${suffix}`;
}

function escapeHtml(s) {
  return String(s ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function renderSparkline(points, trend) {
  if (!points || points.length < 2) return "";
  const w = 220, h = 34, pad = 3;
  const min = Math.min(...points), max = Math.max(...points), span = max - min || 1;
  const coords = points.map((v, i) => {
    const x = pad + (i / (points.length - 1)) * (w - pad * 2);
    const y = h - pad - ((v - min) / span) * (h - pad * 2);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  const stroke = trend > 0 ? "var(--up)" : trend < 0 ? "var(--down)" : "var(--ink-muted)";
  const fill = trend > 0 ? "var(--up-soft)" : trend < 0 ? "var(--down-soft)" : "rgba(0,0,0,0.05)";
  return `
    <svg class="sparkline-svg" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">
      <polygon points="${pad},${h} ${coords.join(" ")} ${w - pad},${h}" fill="${fill}"></polygon>
      <polyline points="${coords.join(" ")}" fill="none" stroke="${stroke}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"></polyline>
    </svg>`;
}

function applyColorScheme(isUsColors) {
  usState.usColorMode = isUsColors;
  document.body.classList.toggle("us-colors", isUsColors);
  const btn = $("colorToggleBtn");
  if (btn) btn.textContent = isUsColors ? "美股綠漲紅跌" : "台股紅漲綠跌";
  try {
    localStorage.setItem("us_color_mode", isUsColors ? "us" : "tw");
  } catch {}
}

function applyUsModeOrder(mode) {
  const overview = $("us-view-overview");
  if (overview) {
    const order =
      mode === "premarket"
        ? ["us-sec-summary", "us-sec-macro", "us-sec-indices", "us-sec-watchlist", "us-sec-movers"]
        : ["us-sec-summary", "us-sec-indices", "us-sec-macro", "us-sec-movers", "us-sec-watchlist"];
    for (const id of order) {
      const node = $(id);
      if (node && node.parentElement === overview) overview.appendChild(node);
    }
  }
  $("usModePremarketBtn")?.classList.toggle("active", mode === "premarket");
  $("usModePostmarketBtn")?.classList.toggle("active", mode === "postmarket");
}

function renderUsMeta(meta) {
  $("usTradingDateLabel").textContent = `美東交易日 ${meta.trading_date} · ${meta.mode_label}`;
  const twTime = meta.fetched_at_tw ? meta.fetched_at_tw.slice(5, 16) : (meta.fetched_at_ny || "");
  const cacheSuffix = (!window.STATIC_MODE && meta.from_cache) ? " (快取)" : "";
  $("usFreshnessLabel").textContent = `更新 ${twTime} 台北${cacheSuffix}`;
  const errs = Object.keys(meta.source_errors || {});
  const notice = $("usErrorNotice");
  if (errs.length) {
    notice.textContent = `部分美股資料暫時逾時，已顯示其餘即時數據（${errs.join(", ")}）`;
    notice.classList.add("visible");
  } else {
    notice.classList.remove("visible");
  }
}

function renderUsSummary(summary) {
  const badge = $("usSentimentBadge");
  badge.textContent = `定調：${summary.sentiment}`;
  badge.className = "sentiment-tag " + (
    summary.sentiment === "偏多" ? "sentiment-bull"
      : summary.sentiment === "偏空" ? "sentiment-bear"
        : "sentiment-neutral"
  );
  $("usSummarySourceLabel").textContent = summary.source_label;
  $("usSummaryHeadline").textContent = summary.headline;
  $("usSummaryBullets").innerHTML = (summary.bullets || [])
    .map((b) => `<li><span class="bullet-topic">${escapeHtml(b.topic)}</span><span>${escapeHtml(b.text)}</span></li>`)
    .join("");
  $("usSummaryChecklist").innerHTML = (summary.checklist || [])
    .map((c) => `<li><span class="check-dot">▸</span><span>${escapeHtml(c)}</span></li>`)
    .join("");
}

function renderUsIndices(indices) {
  $("usIndicesGrid").innerHTML = (indices || [])
    .map(
      (x) => `
      <div class="metric-box">
        <div class="metric-head"><span>${escapeHtml(x.label)}</span><span class="mono">${escapeHtml(x.short)}</span></div>
        <div class="metric-main">
          <span class="metric-value ${clsSign(x.change_pct)}" style="font-size:21px;">${fmtNum(x.price, 2)}</span>
          <span class="metric-delta ${clsSign(x.change_pct)}">${fmtSigned(x.change_pct, 2, "%")}</span>
        </div>
        ${renderSparkline(x.sparkline, x.change_pct)}
      </div>`
    )
    .join("");
}

function renderUsMacro(macro) {
  $("usMacroGrid").innerHTML = (macro || [])
    .map((m) => {
      const dec = m.short === "USD/TWD" ? 3 : 2;
      const cls = m.category === "sentiment" || m.category === "rate" ? "flat" : clsSign(m.change_pct);
      return `
        <div class="ticker-tile">
          <div class="ticker-name">
            <span>${escapeHtml(m.label)}</span>
            <span class="mono">${escapeHtml(m.short)}</span>
          </div>
          <div class="ticker-price">${fmtNum(m.price, dec)}${m.unit === "%" ? "%" : ""}</div>
          <div class="ticker-pct ${cls}">${fmtSigned(m.change_pct, 2, "%")}</div>
        </div>`;
    })
    .join("");
}

function renderUsSectors(sectors) {
  const top = sectors.top || [];
  const bottom = sectors.bottom || [];
  const maxAbs = Math.max(0.5, ...top.map((s) => Math.abs(s.change_pct)), ...bottom.map((s) => Math.abs(s.change_pct)));
  const renderCol = (items) =>
    items
      .map((s) => {
        const w = Math.min(100, (Math.abs(s.change_pct) / maxAbs) * 100);
        const fillCls = s.change_pct >= 0 ? "sector-fill-up" : "sector-fill-down";
        return `
          <div class="sector-row">
            <span class="sector-name" title="${escapeHtml(s.en)}"><strong class="mono">${escapeHtml(s.symbol)}</strong> ${escapeHtml(s.name)}</span>
            <div class="sector-track"><div class="${fillCls}" style="width:${w.toFixed(1)}%"></div></div>
            <span class="num ${clsSign(s.change_pct)}" style="text-align:right;font-weight:600;">${fmtSigned(s.change_pct, 2, "%")}</span>
          </div>`;
      })
      .join("");
  $("usSectorsTop").innerHTML = renderCol(top);
  $("usSectorsBottom").innerHTML = renderCol(bottom);
}

function renderUsWatchlist(watchlist) {
  usState.watchlistCodes = new Set((watchlist || []).map((w) => w.code));
  const tbody = $("usWatchlistBody");
  if (!watchlist || !watchlist.length) {
    tbody.innerHTML = `<tr><td colspan="9" class="empty-state">尚未加入任何美股自選標的，請在右上方搜尋新增。</td></tr>`;
    return;
  }
  tbody.innerHTML = watchlist
    .map((w) => {
      const links = (w.news || [])
        .map((n) => `<a class="mini-link" href="${escapeHtml(n.url)}" target="_blank" rel="noopener"><span class="badge badge-tag">新聞</span> ${escapeHtml(n.title)}</a>`)
        .join("");
      const posTxt = w.pos_52w !== null && w.pos_52w !== undefined ? `52W ${w.pos_52w}%` : "--";
      return `
        <tr>
          <td>
            <div class="stock-cell">
              <span class="stock-code">${escapeHtml(w.code)}</span>
              <span class="stock-name">${escapeHtml(w.name)}</span>
            </div>
          </td>
          <td class="num ${clsSign(w.change_pct)}">${w.found ? "$" + fmtNum(w.price, 2) : "--"}</td>
          <td class="num ${clsSign(w.change_pct)}" style="font-weight:600;">${w.found ? fmtSigned(w.change_pct, 2, "%") : "--"}</td>
          <td class="num">${w.pe ? fmtNum(w.pe, 1) : "--"} / ${w.forward_pe ? fmtNum(w.forward_pe, 1) : "--"}</td>
          <td class="num">${w.dividend_yield ? fmtNum(w.dividend_yield, 2) + "%" : "--"}</td>
          <td class="num">${w.market_cap_b ? "$" + fmtNum(w.market_cap_b, 0) + "B" : "--"}</td>
          <td class="num"><span class="mono">${w.volume_ratio ? w.volume_ratio.toFixed(1) + "x" : "--"}</span> · <span class="section-sub">${posTxt}</span></td>
          <td>
            ${w.note ? `<div class="section-sub">${escapeHtml(w.note)}</div>` : ""}
            ${links ? `<div class="watchlist-sub-alerts">${links}</div>` : (!w.note ? `<span class="section-sub">—</span>` : "")}
          </td>
          <td class="num local-only"><button class="btn btn-ghost btn-sm" data-us-remove="${escapeHtml(w.code)}">移除</button></td>
        </tr>`;
    })
    .join("");
}

function renderUsMovers() {
  if (!usState.briefing) return;
  const rows = usState.briefing.movers[usState.activeMoverTab] || [];
  const tbody = $("usMoverTableBody");
  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="7" class="empty-state">尚無資料</td></tr>`;
    return;
  }
  tbody.innerHTML = rows
    .map((r) => {
      const watched = usState.watchlistCodes.has(r.symbol);
      return `
        <tr>
          <td>
            <div class="stock-cell">
              <span class="stock-code">${escapeHtml(r.symbol)}</span>
              <span class="stock-name">${escapeHtml(String(r.name).slice(0, 18))}</span>
            </div>
          </td>
          <td class="num">$${fmtNum(r.price, 2)}</td>
          <td class="num ${clsSign(r.change_pct)}" style="font-weight:600;">${fmtSigned(r.change_pct, 2, "%")}</td>
          <td class="num ${r.volume_ratio >= 1.3 ? "up" : ""}">${r.volume_ratio ? r.volume_ratio.toFixed(2) + "x" : "--"}</td>
          <td class="num">${r.pe ? fmtNum(r.pe, 1) : "--"}</td>
          <td class="num">$${fmtNum(r.market_cap_b, 0)}B</td>
          <td class="num local-only">
            <button class="btn btn-sm ${watched ? "btn-ghost" : ""}" data-us-add="${escapeHtml(r.symbol)}" data-us-name="${escapeHtml(r.name)}" ${watched ? "disabled" : ""}>
              ${watched ? "已追蹤" : "+"}
            </button>
          </td>
        </tr>`;
    })
    .join("");
}

function renderUsValueTable() {
  const data = usState.valueScreen;
  const tbody = $("usValueTableBody");
  if (!data) return;
  const meta = data.meta || {};
  const actionCnt = meta.actionable_count ?? meta.undervalued_count ?? 0;
  const aboveCnt = meta.above_ma200_count ?? 0;
  const passCnt = meta.passed_quality_filter || 0;
  const abovePct = passCnt > 0 ? Math.round((aboveCnt / passCnt) * 100) : 0;

  $("usValueMetaSub").textContent =
    `掃描 ${meta.universe_scanned || 0} 檔標普／那指藍籌 → 品質排雷通過 ${passCnt} 檔 → 站上年線多頭精選 ${actionCnt} 檔（跌破年線自動隔離至觀察名單防接刀）`;

  const valBadge = $("usNavBadgeValue");
  if (valBadge && actionCnt > 0) {
    valBadge.textContent = actionCnt;
    valBadge.style.display = "inline-flex";
  }

  const kpiStrip = $("usValueKpiStrip");
  if (kpiStrip) {
    kpiStrip.innerHTML = `
      <div class="kpi-pill-card">
        <div class="kpi-pill-label">站上年線多頭精選</div>
        <div class="kpi-pill-value up">${actionCnt} 檔</div>
        <div class="kpi-pill-sub">GARP 趨勢 ${(data.garp_trend_picks || []).length} 檔｜FCF 複利 ${(data.fcf_compounders || []).length} 檔</div>
      </div>
      <div class="kpi-pill-card">
        <div class="kpi-pill-label">標普／那指藍籌股池</div>
        <div class="kpi-pill-value">${meta.universe_scanned || 0} 檔</div>
        <div class="kpi-pill-sub">品質排雷通過 ${passCnt} 檔（涵蓋 11 大產業）</div>
      </div>
      <div class="kpi-pill-card">
        <div class="kpi-pill-label">成分股站上年線比例</div>
        <div class="kpi-pill-value ${abovePct >= 50 ? "up" : "down"}">${abovePct}%</div>
        <div class="kpi-pill-sub">${aboveCnt}/${passCnt} 檔站上 MA200｜SPY ${meta.spy_above_ma200 ? "多頭" : "年線下"}</div>
      </div>
      <div class="kpi-pill-card">
        <div class="kpi-pill-label">10Y 零未來函數回測</div>
        <div class="kpi-pill-value up" style="font-size:17px;">+687.5% vs SPY +278%</div>
        <div class="kpi-pill-sub">更新 ${(meta.fetched_at || "--").slice(0, 16)}（台北時間）</div>
      </div>
    `;
  }

  const rows = data[usState.activeValueTab] || [];
  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="11" class="empty-state">此分類目前無符合條件標的</td></tr>`;
    return;
  }
  tbody.innerHTML = rows
    .map((x) => {
      const v = x.valuations || {};
      const s = x.scores || {};
      const tr = x.trend || {};
      const watched = usState.watchlistCodes.has(x.symbol);
      const rg = x.revenue_growth_pct !== null && x.revenue_growth_pct !== undefined ? fmtSigned(x.revenue_growth_pct, 1, "%") : "--";
      const fcfy = x.fcf_yield_pct ? fmtNum(x.fcf_yield_pct, 1) + "%" : "--";
      const oy = x.owner_yield_pct !== null && x.owner_yield_pct !== undefined ? fmtNum(x.owner_yield_pct, 1) + "%" : "--";
      const r6 = tr.ret_6m_pct !== null && tr.ret_6m_pct !== undefined ? fmtSigned(tr.ret_6m_pct, 1, "%") : "--";
      const m2 = tr.ma200_diff_pct !== null && tr.ma200_diff_pct !== undefined ? fmtSigned(tr.ma200_diff_pct, 1, "%") : "--";
      const peg = x.forward_peg ? fmtNum(x.forward_peg, 2) : "--";
      const pegCls = x.forward_peg && x.forward_peg <= 1.5 ? "up" : (x.forward_peg > 2.6 ? "down" : "flat");
      const trBadgeCls = tr.above_ma200 ? "badge-watch" : "badge-sell";
      const scoreTip = `品質 ${fmtNum(s.quality, 0)}/40 · 成長 ${fmtNum(s.growth, 0)}/25 · 估值 ${fmtNum(s.valuation, 0)}/20 · 動能 ${fmtNum(s.momentum, 0)}/15｜模型參考價 $${fmtNum(v.intrinsic_value, 1)}`;
      return `
        <tr>
          <td>
            <div class="stock-cell">
              <span class="stock-code">${escapeHtml(x.symbol)}</span>
              <span class="stock-name">${escapeHtml(String(x.name).slice(0, 18))}</span>
            </div>
          </td>
          <td><span class="section-sub">${escapeHtml(x.sector)}</span></td>
          <td class="num" style="font-weight:600;">$${fmtNum(x.price, 2)}</td>
          <td class="num">
            <span>${fmtNum(x.forward_pe, 1)}</span> / <strong class="${pegCls}">${peg}</strong>
          </td>
          <td class="num">${fmtNum(x.roe_pct, 1)}%</td>
          <td class="num ${clsSign(x.revenue_growth_pct || 0)}" style="font-weight:600;">${rg}</td>
          <td class="num" title="FCF 殖利率 ${fcfy}｜總股東報酬潛力(FCF殖利率 + 0.7×營收成長) ${oy}">
            <span>${fcfy}</span> / <strong>${oy}</strong>
          </td>
          <td class="num" title="年線 MA200: $${tr.ma200 ? fmtNum(tr.ma200, 1) : "--"}">
            <span class="${clsSign(tr.ret_6m_pct || 0)}" style="font-weight:600;">${r6}</span>
            <span class="section-sub">(${m2})</span>
          </td>
          <td><span class="badge ${trBadgeCls}">${escapeHtml(tr.label || "--")}</span></td>
          <td class="num" title="${escapeHtml(scoreTip)}"><strong>${fmtNum(s.total, 1)}</strong></td>
          <td class="num local-only">
            <button class="btn btn-sm ${watched ? "btn-ghost" : ""}" data-us-add="${escapeHtml(x.symbol)}" data-us-name="${escapeHtml(x.name)}" ${watched ? "disabled" : ""}>
              ${watched ? "已追蹤" : "+ 追蹤"}
            </button>
          </td>
        </tr>`;
    })
    .join("");
}

function renderUsNews() {
  if (!usState.briefing) return;
  let items = usState.briefing.news.all_news || [];
  const newsBadge = $("usNavBadgeNews");
  if (newsBadge && items.length > 0) {
    newsBadge.textContent = items.length;
    newsBadge.style.display = "inline-flex";
  }
  const tab = usState.activeNewsTab;
  if (tab === "watchlist") items = items.filter((n) => n.is_watchlist);
  else if (tab === "ai") items = items.filter((n) => (n.tags || []).includes("AI/半導體"));
  else if (tab === "macro") items = items.filter((n) => (n.tags || []).includes("總經/央行"));

  const q = usState.newsQuery.trim().toLowerCase();
  if (q) {
    items = items.filter((n) => `${n.title} ${n.summary} ${(n.tags || []).join(" ")}`.toLowerCase().includes(q));
  }
  $("usNewsCountSub").textContent = `顯示 ${items.length} 則新聞（美股自選相關 ${usState.briefing.news.watchlist_count} 則）`;
  const box = $("usNewsFeedList");
  if (!items.length) {
    box.innerHTML = `<div class="empty-state">目前無符合條件的美股新聞</div>`;
    return;
  }
  box.innerHTML = items
    .map(
      (n) => `
      <article class="feed-item">
        <div>
          <a class="feed-title" href="${escapeHtml(n.url)}" target="_blank" rel="noopener">${escapeHtml(n.title)}</a>
          ${n.summary ? `<p class="feed-summary">${escapeHtml(n.summary)}</p>` : ""}
          <div class="feed-meta">
            ${n.is_watchlist ? `<span class="badge badge-watch">自選相關</span>` : ""}
            ${(n.tags || []).map((t) => `<span class="badge badge-tag">${escapeHtml(t)}</span>`).join("")}
            <span>${escapeHtml(n.source)}</span>
            <span>${escapeHtml(n.published_at)}</span>
          </div>
        </div>
      </article>`
    )
    .join("");
}

async function loadUsBriefing({ mode = usState.mode, refresh = false } = {}) {
  setLoading(true);
  try {
    let data;
    if (window.STATIC_MODE) {
      const targetMode = mode === "premarket" ? "premarket" : "postmarket";
      const res = await fetch(`./data/us_${targetMode}.json`, { cache: "no-cache" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      data = await res.json();
    } else {
      const res = await fetch(`/api/us/briefing?mode=${encodeURIComponent(mode)}&refresh=${refresh ? "true" : "false"}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      data = await res.json();
    }
    usState.briefing = data;
    usState.mode = data.meta.mode;
    applyUsModeOrder(usState.mode);
    renderUsMeta(data.meta);
    renderUsSummary(data.summary);
    renderUsIndices(data.market.indices);
    renderUsMacro(data.macro);
    renderUsSectors(data.market.sectors);
    renderUsWatchlist(data.watchlist);
    renderUsMovers();
    renderUsNews();
    if (usState.valueScreen) renderUsValueTable();
    if (refresh) showToast(window.STATIC_MODE ? "靜態網頁版每日由 GitHub Actions 定時自動更新" : "已更新最新美股行情與新聞");
  } catch (err) {
    showToast(`美股資料載入失敗：${err.message}`, 3500);
  } finally {
    setLoading(false);
  }
}

async function loadUsValueScreen(refresh = false) {
  try {
    const url = window.STATIC_MODE ? "./data/us_value.json" : `/api/us/value-screen?refresh=${refresh ? "true" : "false"}`;
    const res = await fetch(url, { cache: "no-cache" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    usState.valueScreen = await res.json();
    renderUsValueTable();
  } catch (err) {
    $("usValueMetaSub").textContent = `美股價值選股載入失敗：${err.message}`;
  }
}

async function addUsWatchlist(code, name = "", note = "") {
  const sym = code.trim().toUpperCase();
  if (!sym) return;
  try {
    const res = await fetch("/api/us/watchlist", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: sym, name, note }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    showToast(`已將 ${sym} 加入美股自選股`);
    await loadUsBriefing({ mode: usState.mode, refresh: false });
  } catch (err) {
    showToast(`加入失敗：${err.message}`);
  }
}

async function removeUsWatchlist(code) {
  try {
    const res = await fetch(`/api/us/watchlist/${encodeURIComponent(code)}`, { method: "DELETE" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    showToast(`已移除美股自選 ${code}`);
    await loadUsBriefing({ mode: usState.mode, refresh: false });
  } catch (err) {
    showToast(`移除失敗：${err.message}`);
  }
}

async function queryUsAutocomplete(q) {
  const box = $("usStockAutocomplete");
  if (!box || !q.trim()) {
    box?.classList.remove("open");
    return;
  }
  try {
    const res = await fetch(`/api/us/stocks/search?q=${encodeURIComponent(q.trim())}`);
    const data = await res.json();
    const list = data.results || [];
    if (!list.length) {
      box.classList.remove("open");
      return;
    }
    box.innerHTML = list
      .map(
        (s) => `
        <div class="autocomplete-item" data-us-ac-code="${escapeHtml(s.code)}" data-us-ac-name="${escapeHtml(s.name)}">
          <span><strong class="mono">${escapeHtml(s.code)}</strong> ${escapeHtml(String(s.name).slice(0, 26))}</span>
          <span class="badge">${escapeHtml(s.exchange)}</span>
        </div>`
      )
      .join("");
    box.classList.add("open");
  } catch {
    box.classList.remove("open");
  }
}

function bindUsEvents() {
  $("usModePremarketBtn")?.addEventListener("click", () => loadUsBriefing({ mode: "premarket", refresh: false }));
  $("usModePostmarketBtn")?.addEventListener("click", () => loadUsBriefing({ mode: "postmarket", refresh: false }));
  $("colorToggleBtn")?.addEventListener("click", () => applyColorScheme(!usState.usColorMode));

  $("usPrimaryViewNav")?.addEventListener("click", (e) => {
    const btn = e.target.closest(".subnav-btn");
    if (!btn) return;
    switchUsPrimaryView(btn.dataset.view, { updateHash: true, scrollTop: true });
  });

  window.addEventListener("hashchange", () => {
    const hashView = window.location.hash.replace(/^#/, "");
    if (US_VALID_VIEWS.includes(hashView) && hashView !== usState.activeView) {
      switchUsPrimaryView(hashView, { updateHash: false, scrollTop: true });
    }
  });

  $("usMoverTabs")?.addEventListener("click", (e) => {
    const btn = e.target.closest(".tab-btn");
    if (!btn) return;
    $("usMoverTabs").querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    usState.activeMoverTab = btn.dataset.tab;
    renderUsMovers();
  });

  $("usValueTabs")?.addEventListener("click", (e) => {
    const btn = e.target.closest(".tab-btn");
    if (!btn) return;
    $("usValueTabs").querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    usState.activeValueTab = btn.dataset.tab;
    renderUsValueTable();
  });

  $("usNewsTabs")?.addEventListener("click", (e) => {
    const btn = e.target.closest(".tab-btn");
    if (!btn) return;
    $("usNewsTabs").querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    usState.activeNewsTab = btn.dataset.tab;
    renderUsNews();
  });

  $("usNewsSearchInput")?.addEventListener("input", (e) => {
    usState.newsQuery = e.target.value;
    renderUsNews();
  });

  $("usStockSearchInput")?.addEventListener("input", (e) => {
    usState.selectedSuggestionName = "";
    clearTimeout(usState.searchTimer);
    usState.searchTimer = setTimeout(() => queryUsAutocomplete(e.target.value), 200);
  });

  $("usStockAutocomplete")?.addEventListener("click", (e) => {
    const item = e.target.closest(".autocomplete-item");
    if (!item) return;
    $("usStockSearchInput").value = item.dataset.usAcCode;
    usState.selectedSuggestionName = item.dataset.usAcName;
    $("usStockAutocomplete").classList.remove("open");
    $("usStockNoteInput").focus();
  });

  document.addEventListener("click", (e) => {
    if (!e.target.closest(".search-wrap")) $("usStockAutocomplete")?.classList.remove("open");
    const rem = e.target.closest("[data-us-remove]");
    if (rem) return removeUsWatchlist(rem.dataset.usRemove);
    const add = e.target.closest("[data-us-add]");
    if (add && !add.disabled) return addUsWatchlist(add.dataset.usAdd, add.dataset.usName || "");
  });

  $("usWatchlistAddForm")?.addEventListener("submit", (e) => {
    e.preventDefault();
    const raw = $("usStockSearchInput").value.trim();
    if (!raw) return;
    addUsWatchlist(raw.split(/\s+/)[0], usState.selectedSuggestionName, $("usStockNoteInput").value.trim());
    $("usStockSearchInput").value = "";
    $("usStockNoteInput").value = "";
    usState.selectedSuggestionName = "";
    $("usStockAutocomplete").classList.remove("open");
  });

  document.addEventListener("keydown", (e) => {
    if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) return;
    if (e.key === "1") {
      switchUsPrimaryView("overview", { updateHash: true, scrollTop: true });
    } else if (e.key === "2") {
      switchUsPrimaryView("value", { updateHash: true, scrollTop: true });
    } else if (e.key === "3") {
      switchUsPrimaryView("news", { updateHash: true, scrollTop: true });
    } else if (e.key === "/") {
      e.preventDefault();
      switchUsPrimaryView("news", { updateHash: true, scrollTop: false });
      $("usNewsSearchInput")?.focus();
    }
  });
}

function applyPageTheme(theme) {
  const valid = ["paper", "dark", "slate"].includes(theme) ? theme : "paper";
  if (valid === "paper") {
    document.documentElement.removeAttribute("data-theme");
  } else {
    document.documentElement.setAttribute("data-theme", valid);
  }
  const sel = $("themeSelect");
  if (sel) sel.value = valid;
  try {
    localStorage.setItem("brief_theme", valid);
  } catch {}
}

document.addEventListener("DOMContentLoaded", () => {
  if (window.STATIC_MODE) {
    document.body.classList.add("static-mode");
  }
  try {
    applyPageTheme(localStorage.getItem("brief_theme") || "paper");
  } catch {
    applyPageTheme("paper");
  }
  $("themeSelect")?.addEventListener("change", (e) => {
    applyPageTheme(e.target.value);
    const label = e.target.options[e.target.selectedIndex]?.text || "";
    showToast(`已切換為${label}`);
  });
  try {
    const saved = localStorage.getItem("us_color_mode");
    applyColorScheme(saved !== "tw");
  } catch {
    applyColorScheme(true);
  }

  const initialHash = window.location.hash.replace(/^#/, "");
  if (US_VALID_VIEWS.includes(initialHash)) {
    switchUsPrimaryView(initialHash, { updateHash: false, scrollTop: false });
  }

  bindUsEvents();
  loadUsBriefing({ mode: "auto", refresh: false });
  loadUsValueScreen(false);
});
