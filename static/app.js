/* ==========================================================================
   TWStock Brief — Interactive Frontend Controller
   ========================================================================== */

const state = {
  mode: "auto",
  activeView: "overview",
  briefing: null,
  valueScreen: null,
  themeScreen: null,
  daytradeScreen: null,
  chipScreen: null,
  activeMoverTab: "strong",
  activeValueTab: "buffett_picks",
  activeThemeLeaderTab: "trend_leaders",
  activeDaytradeTab: "top_picks",
  activeChipScreenTab: "value_chip_confluence",
  activeNewsTab: "all",
  newsQuery: "",
  watchlistCodes: new Set(),
  searchTimer: null,
  selectedSuggestionName: "",
};

const VALID_VIEWS = ["overview", "value", "themes", "daytrade", "chips", "news"];
const $ = (id) => document.getElementById(id);

function showToast(msg, duration = 2600) {
  const el = $("toast");
  if (!el) return;
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => el.classList.remove("show"), duration);
}

function setLoading(isLoading) {
  $("loadingBar")?.classList.toggle("active", isLoading);
}

function switchPrimaryView(view, { updateHash = true, scrollTop = false } = {}) {
  const target = VALID_VIEWS.includes(view) ? view : "overview";
  state.activeView = target;

  document.querySelectorAll("#primaryViewNav .subnav-btn").forEach((btn) => {
    const isAct = btn.dataset.view === target;
    btn.classList.toggle("active", isAct);
    btn.setAttribute("aria-selected", isAct ? "true" : "false");
  });

  VALID_VIEWS.forEach((v) => {
    $(`view-${v}`)?.classList.toggle("active", v === target);
  });

  if (updateHash && window.location.hash !== `#${target}`) {
    history.replaceState(null, "", `#${target}`);
  }
  if (scrollTop) {
    window.scrollTo({ top: 0, behavior: "instant" });
  }
}

function clsSign(val) {
  if (val > 0) return "up";
  if (val < 0) return "down";
  return "flat";
}

function fmtNum(val, decimals = 2) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "--";
  return Number(val).toLocaleString("en-US", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

function fmtSigned(val, decimals = 2, suffix = "") {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "--";
  const n = Number(val);
  const sign = n > 0 ? "+" : "";
  return `${sign}${fmtNum(n, decimals)}${suffix}`;
}

function fmtIntSigned(val) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "--";
  const n = Math.round(Number(val));
  const sign = n > 0 ? "+" : "";
  return `${sign}${n.toLocaleString("en-US")}`;
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function renderSparkline(svgEl, points, trendPositive) {
  if (!svgEl || !points || points.length < 2) {
    if (svgEl) svgEl.innerHTML = "";
    return;
  }
  const w = 220;
  const h = 36;
  const pad = 3;
  const min = Math.min(...points);
  const max = Math.max(...points);
  const span = max - min || 1;
  const coords = points.map((v, i) => {
    const x = pad + (i / (points.length - 1)) * (w - pad * 2);
    const y = h - pad - ((v - min) / span) * (h - pad * 2);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  const stroke = trendPositive > 0 ? "var(--up)" : trendPositive < 0 ? "var(--down)" : "var(--ink-muted)";
  const fill = trendPositive > 0 ? "var(--up-soft)" : trendPositive < 0 ? "var(--down-soft)" : "rgba(0,0,0,0.06)";
  const areaCoords = `${pad},${h} ${coords.join(" ")} ${w - pad},${h}`;
  svgEl.innerHTML = `
    <polygon points="${areaCoords}" fill="${fill}"></polygon>
    <polyline points="${coords.join(" ")}" fill="none" stroke="${stroke}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"></polyline>
  `;
}

/* ---------- Layout Ordering for Pre-Market vs Post-Market (Overview Tab) ---------- */
function applyModeOrder(mode) {
  const overview = $("view-overview");
  if (overview) {
    const order =
      mode === "premarket"
        ? ["sec-summary", "sec-global", "sec-market", "sec-watchlist", "sec-movers"]
        : ["sec-summary", "sec-market", "sec-movers", "sec-watchlist", "sec-global"];

    for (const id of order) {
      const node = $(id);
      if (node && node.parentElement === overview) overview.appendChild(node);
    }
  }

  $("modePremarketBtn")?.classList.toggle("active", mode === "premarket");
  $("modePostmarketBtn")?.classList.toggle("active", mode === "postmarket");
}

/* ---------- Section Renderers ---------- */
function renderMeta(meta) {
  const fetched = meta.fetched_at || "";
  const reportDate = fetched.length >= 10 ? fetched.slice(0, 10) : (meta.trading_date || "");
  const updatedMdHm = fetched.length >= 16 ? fetched.slice(5, 16) : fetched;
  const cacheSuffix = (!window.STATIC_MODE && meta.from_cache) ? " (快取)" : "";

  if (meta.mode === "premarket") {
    $("tradingDateLabel").textContent = `${reportDate} · ${meta.mode_label}`;
    $("freshnessLabel").textContent =
      `更新 ${updatedMdHm}${cacheSuffix}｜前盤 ${meta.trading_date || "--"}`;
  } else {
    $("tradingDateLabel").textContent = `交易日 ${meta.trading_date} · ${meta.mode_label}`;
    $("freshnessLabel").textContent = `更新 ${updatedMdHm}${cacheSuffix}`;
  }

  const errEntries = Object.entries(meta.source_errors || {});
  const notice = $("errorNotice");
  if (errEntries.length > 0) {
    notice.textContent = `部分資料來源暫時逾時，已自動降級顯示其餘即時資料（${errEntries.map(([k]) => k).join(", ")}）`;
    notice.classList.add("visible");
  } else {
    notice.classList.remove("visible");
  }
}

function renderSummary(summary) {
  const badge = $("sentimentBadge");
  badge.textContent = `定調：${summary.sentiment}`;
  badge.className = "sentiment-tag " + (
    summary.sentiment === "偏多" ? "sentiment-bull"
      : summary.sentiment === "偏空" ? "sentiment-bear"
        : "sentiment-neutral"
  );

  $("summarySourceLabel").textContent = summary.ai_error
    ? `${summary.source_label}（AI 回退：${summary.ai_error.slice(0, 60)}）`
    : summary.source_label;

  $("summaryHeadline").textContent = summary.headline;

  $("summaryBullets").innerHTML = (summary.bullets || [])
    .map(
      (b) => `
      <li>
        <span class="bullet-topic">${escapeHtml(b.topic)}</span>
        <span>${escapeHtml(b.text)}</span>
      </li>`
    )
    .join("");

  $("summaryChecklist").innerHTML = (summary.checklist || [])
    .map((c) => `<li><span class="check-dot">▸</span><span>${escapeHtml(c)}</span></li>`)
    .join("");
}

function renderGlobalMarket(globalMarket) {
  const indicators = globalMarket.indicators || [];
  if (!indicators.length) {
    $("globalGrid").innerHTML = `<div class="empty-state">目前尚無國際盤報價</div>`;
    $("adrCallout").style.display = "none";
    return;
  }

  $("globalGrid").innerHTML = indicators
    .map((g) => {
      const isFut = g.category === "futures";
      const decimals = isFut ? 0 : g.category === "fx" ? 3 : 2;
      const cls = g.category === "sentiment" ? "flat" : clsSign(g.change_pct);
      const pctText = isFut
        ? `${fmtIntSigned(g.change)} (${fmtSigned(g.change_pct, 2, "%")})`
        : fmtSigned(g.change_pct, 2, "%");
      const tip = isFut && g.open
        ? `${g.session_date || ""} 台指期夜盤｜開 ${fmtNum(g.open, 0)} / 高 ${fmtNum(g.high, 0)} / 低 ${fmtNum(g.low, 0)}`
        : (g.updated_at ? `更新 ${g.updated_at}` : "");
      return `
        <div class="ticker-tile${isFut ? " ticker-tile-featured" : ""}"${tip ? ` title="${escapeHtml(tip)}"` : ""}>
          <div class="ticker-name">
            <span>${escapeHtml(g.label)}</span>
            <span class="mono">${escapeHtml(g.short)}</span>
          </div>
          <div class="ticker-price">${fmtNum(g.price, decimals)}</div>
          <div class="ticker-pct ${cls}">${pctText}</div>
        </div>
      `;
    })
    .join("");

  const adr = globalMarket.tsm_adr_analysis;
  const callout = $("adrCallout");
  if (adr && adr.premium_pct !== null && adr.premium_pct !== undefined) {
    const premCls = clsSign(adr.premium_pct);
    callout.style.display = "flex";
    callout.innerHTML = `
      <span>
        <strong>台積電 ADR 溢價換算：</strong>
        ADR <span class="mono">${fmtNum(adr.tsm_adr_usd, 2)} USD</span> × 匯率 <span class="mono">${fmtNum(adr.usd_twd, 3)}</span> ÷ 5
        ≈ 折合台股 <strong class="mono">${fmtNum(adr.implied_2330_twd, 1)} 元</strong>（現貨 ${fmtNum(adr.spot_2330_twd, 1)} 元）
      </span>
      <span class="mono ${premCls}" style="font-weight:700;">折溢價 ${fmtSigned(adr.premium_pct, 2, "%")}</span>
    `;
  } else {
    callout.style.display = "none";
  }
}

function renderMarketOverview(market) {
  const taiex = market.taiex || {};
  const tpex = market.tpex || {};
  const breadth = market.breadth || {};
  const avg5 = market.avg_5d_turnover_yi || 0;

  $("taiexDate").textContent = taiex.date || "";
  $("taiexClose").textContent = fmtNum(taiex.close, 2);
  $("taiexClose").className = `metric-value ${clsSign(taiex.change)}`;
  $("taiexDelta").textContent = `${fmtSigned(taiex.change, 2)} (${fmtSigned(taiex.change_pct, 2, "%")})`;
  $("taiexDelta").className = `metric-delta ${clsSign(taiex.change)}`;
  renderSparkline(
    $("taiexSparkline"),
    (market.taiex_history || []).map((x) => x.close),
    taiex.change
  );

  $("tpexDate").textContent = tpex.date || "";
  $("tpexClose").textContent = fmtNum(tpex.close, 2);
  $("tpexClose").className = `metric-value ${clsSign(tpex.change)}`;
  $("tpexDelta").textContent = `${fmtSigned(tpex.change, 2)} (${fmtSigned(tpex.change_pct, 2, "%")})`;
  $("tpexDelta").className = `metric-delta ${clsSign(tpex.change)}`;
  renderSparkline(
    $("tpexSparkline"),
    (market.tpex_history || []).map((x) => x.close),
    tpex.change
  );

  const totalYi = breadth.total_turnover_yi || 0;
  $("turnoverVal").textContent = `${fmtNum(totalYi, 1)} 億`;
  if (avg5 > 0 && totalYi > 0) {
    const ratioPct = ((totalYi - avg5) / avg5) * 100;
    $("volCompareLabel").textContent = `5日均量 ${fmtNum(avg5, 0)} 億`;
    $("turnoverSub").textContent = fmtSigned(ratioPct, 1, "%");
    $("turnoverSub").className = `metric-delta ${clsSign(ratioPct)}`;
  }
  $("turnoverBreakdown").textContent = `一般股票 ${fmtNum(breadth.stock_turnover_yi, 0)} 億 · ETF ${fmtNum(breadth.etf_turnover_yi, 0)} 億`;

  const up = breadth.stocks_up || 0;
  const down = breadth.stocks_down || 0;
  const flat = breadth.stocks_flat || 0;
  const sum = up + down + flat || 1;
  $("breadthUpBar").style.width = `${(up / sum) * 100}%`;
  $("breadthFlatBar").style.width = `${(flat / sum) * 100}%`;
  $("breadthDownBar").style.width = `${(down / sum) * 100}%`;
  $("limitCounts").innerHTML = `<span class="up">漲停 ${breadth.stocks_limit_up || 0}</span> / <span class="down">跌停 ${breadth.stocks_limit_down || 0}</span>`;
  $("breadthLegend").innerHTML = `
    <span class="up">上漲 ${up}</span>
    <span>平盤 ${flat}</span>
    <span class="down">下跌 ${down}</span>
  `;
}

function renderWatchlist(watchlist) {
  state.watchlistCodes = new Set(watchlist.map((w) => w.code));
  const tbody = $("watchlistBody");
  if (!watchlist.length) {
    tbody.innerHTML = `<tr><td colspan="9" class="empty-state">尚未加入任何自選股，請在右上方輸入股票代號新增。</td></tr>`;
    return;
  }

  tbody.innerHTML = watchlist
    .map((w) => {
      const alertLinks = [
        ...(w.announcements || []).map(
          (m) => `<a class="mini-link" href="${escapeHtml(m.url)}" target="_blank" rel="noopener"><span class="badge badge-watch">重訊</span> ${escapeHtml(m.title)}</a>`
        ),
        ...(w.news || []).slice(0, 2).map(
          (n) => `<a class="mini-link" href="${escapeHtml(n.url)}" target="_blank" rel="noopener"><span class="badge badge-tag">新聞</span> ${escapeHtml(n.title)}</a>`
        ),
      ].join("");

      const noteHtml = w.note ? `<div class="section-sub">${escapeHtml(w.note)}</div>` : "";
      return `
        <tr>
          <td>
            <div class="stock-cell">
              <span class="stock-code">${escapeHtml(w.code)}</span>
              <span class="stock-name">${escapeHtml(w.name)}</span>
              ${w.market === "TPEX" ? `<span class="badge">櫃</span>` : ""}
            </div>
          </td>
          <td class="num ${clsSign(w.change)}">${w.found ? fmtNum(w.close, 2) : "--"}</td>
          <td class="num ${clsSign(w.change_pct)}" style="font-weight:600;">${w.found ? fmtSigned(w.change_pct, 2, "%") : "--"}</td>
          <td class="num">${w.found ? w.volume_lots.toLocaleString("en-US") : "--"}</td>
          <td class="num ${clsSign(w.foreign_lots)}">${fmtIntSigned(w.foreign_lots)}</td>
          <td class="num ${clsSign(w.trust_lots)}">${fmtIntSigned(w.trust_lots)}</td>
          <td class="num ${clsSign(w.inst_total_lots)}" style="font-weight:600;">${fmtIntSigned(w.inst_total_lots)}</td>
          <td>
            ${noteHtml}
            ${alertLinks ? `<div class="watchlist-sub-alerts">${alertLinks}</div>` : (!w.note ? `<span class="section-sub">無異常重訊</span>` : "")}
          </td>
          <td class="num local-only">
            <button class="btn btn-ghost btn-sm" data-remove-code="${escapeHtml(w.code)}" title="移除自選">移除</button>
          </td>
        </tr>
      `;
    })
    .join("");
}

function renderChips(chips) {
  const inst = chips.institutional || {};
  const margin = chips.margin || {};
  $("chipsDateSub").textContent = `資料日 ${inst.date || margin.date || ""}｜單位：億元 / 張`;

  const cards = [
    { label: "三大法人合計", val: inst.total_yi, suffix: " 億", sub: "外資+投信+自營" },
    { label: "外資買賣超", val: inst.foreign_yi, suffix: " 億", sub: "含陸資與外資自營" },
    { label: "投信買賣超", val: inst.trust_yi, suffix: " 億", sub: "內資法人動向" },
    { label: "自營商合計", val: inst.dealer_total_yi, suffix: " 億", sub: `自行 ${fmtSigned(inst.dealer_self_yi, 1)} / 避險 ${fmtSigned(inst.dealer_hedge_yi, 1)}` },
    { label: "上市融資變化", val: margin.margin_change_yi, suffix: " 億", sub: `餘額 ${fmtNum(margin.margin_balance_yi, 1)} 億` },
    { label: "上市融券變化", val: margin.short_lots_change, suffix: " 張", isInt: true, sub: `餘額 ${(margin.short_lots || 0).toLocaleString("en-US")} 張` },
  ];

  $("chipSummaryRow").innerHTML = cards
    .map((c) => {
      const formatted = c.isInt ? `${fmtIntSigned(c.val)}${c.suffix}` : fmtSigned(c.val, 2, c.suffix);
      return `
        <div class="chip-stat">
          <div class="chip-stat-label">${c.label}</div>
          <div class="chip-stat-val ${clsSign(c.val)}">${formatted}</div>
          <div class="chip-stat-sub">${escapeHtml(c.sub)}</div>
        </div>
      `;
    })
    .join("");
}

function renderSectors(sectors) {
  const top = sectors.top || [];
  const bottom = sectors.bottom || [];
  const maxAbs = Math.max(
    1,
    ...top.map((s) => Math.abs(s.change_pct)),
    ...bottom.map((s) => Math.abs(s.change_pct))
  );

  const renderList = (items, isUp) =>
    items
      .map((s) => {
        const w = Math.min(100, (Math.abs(s.change_pct) / maxAbs) * 100);
        return `
          <div class="sector-row">
            <span class="sector-name" title="${escapeHtml(s.full_name)}">${escapeHtml(s.name)}</span>
            <div class="sector-track">
              <div class="${isUp ? "sector-fill-up" : "sector-fill-down"}" style="width:${w.toFixed(1)}%"></div>
            </div>
            <span class="num ${clsSign(s.change_pct)}" style="text-align:right;font-weight:600;">${fmtSigned(s.change_pct, 2, "%")}</span>
          </div>
        `;
      })
      .join("");

  $("sectorsTop").innerHTML = renderList(top, true) || `<div class="empty-state">無資料</div>`;
  $("sectorsBottom").innerHTML = renderList(bottom, false) || `<div class="empty-state">無資料</div>`;
}

function renderMoverTable() {
  if (!state.briefing) return;
  const rows = state.briefing.movers[state.activeMoverTab] || [];
  const tbody = $("moverTableBody");
  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="7" class="empty-state">尚無個股行情資料</td></tr>`;
    return;
  }

  tbody.innerHTML = rows
    .slice(0, 10)
    .map((r) => {
      const watched = state.watchlistCodes.has(r.code);
      const limitBadge = r.is_limit_up
        ? `<span class="badge badge-limit-up">漲停</span>`
        : r.is_limit_down
          ? `<span class="badge badge-limit-down">跌停</span>`
          : "";
      return `
        <tr>
          <td>
            <div class="stock-cell">
              <span class="stock-code">${escapeHtml(r.code)}</span>
              <span class="stock-name">${escapeHtml(r.name)}</span>
              ${limitBadge}
            </div>
          </td>
          <td class="num">${fmtNum(r.close, 2)}</td>
          <td class="num ${clsSign(r.change_pct)}" style="font-weight:600;">${fmtSigned(r.change_pct, 2, "%")}</td>
          <td class="num">${r.volume_lots.toLocaleString("en-US")}</td>
          <td class="num">${fmtNum(r.trade_value_yi, 1)}</td>
          <td class="num ${clsSign(r.inst_total_lots)}">${fmtIntSigned(r.inst_total_lots)}</td>
          <td class="num local-only">
            <button class="btn btn-sm ${watched ? "btn-ghost" : ""}" data-quick-add="${escapeHtml(r.code)}" data-quick-name="${escapeHtml(r.name)}" ${watched ? "disabled" : ""}>
              ${watched ? "已追蹤" : "+"}
            </button>
          </td>
        </tr>
      `;
    })
    .join("");
}

function renderNewsAndMops() {
  if (!state.briefing) return;
  const totalNews = (state.briefing.news?.all_news || []).length;
  const newsBadge = $("navBadgeNews");
  if (newsBadge && totalNews > 0) {
    newsBadge.textContent = totalNews;
    newsBadge.style.display = "inline-flex";
  }
  const tab = state.activeNewsTab;
  const q = state.newsQuery.trim().toLowerCase();
  const container = $("newsFeedList");

  if (tab === "mops") {
    let items = state.briefing.mops || [];
    if (q) {
      items = items.filter((m) =>
        `${m.code} ${m.company} ${m.title} ${m.tags.join(" ")}`.toLowerCase().includes(q)
      );
    }
    $("newsCountSub").textContent = `公開資訊觀測站重訊共 ${items.length} 則`;
    if (!items.length) {
      container.innerHTML = `<div class="empty-state">找不到符合條件的重大訊息</div>`;
      return;
    }
    container.innerHTML = items
      .slice(0, 25)
      .map(
        (m) => `
        <article class="feed-item">
          <div>
            <a class="feed-title" href="${escapeHtml(m.url)}" target="_blank" rel="noopener">
              <span class="mono">${escapeHtml(m.code)}</span> ${escapeHtml(m.company)} — ${escapeHtml(m.title)}
            </a>
            ${m.detail ? `<p class="feed-summary">${escapeHtml(m.detail)}</p>` : ""}
            <div class="feed-meta">
              ${m.is_watchlist ? `<span class="badge badge-watch">自選股</span>` : ""}
              ${(m.tags || []).map((t) => `<span class="badge badge-tag">${escapeHtml(t)}</span>`).join("")}
              <span>${escapeHtml(m.date)} ${escapeHtml(m.time)}</span>
              <span>${escapeHtml(m.clause)}</span>
            </div>
          </div>
        </article>`
      )
      .join("");
    return;
  }

  let news = state.briefing.news.all_news || [];
  if (tab === "watchlist") news = news.filter((n) => n.is_watchlist);
  else if (tab === "tw") news = news.filter((n) => n.bucket === "tw");
  else if (tab === "us") news = news.filter((n) => n.bucket === "us");

  if (q) {
    news = news.filter((n) =>
      `${n.title} ${n.summary} ${(n.tags || []).join(" ")} ${(n.related_codes || []).join(" ")}`.toLowerCase().includes(q)
    );
  }

  $("newsCountSub").textContent = `顯示 ${news.length} 則新聞（自選相關 ${state.briefing.news.watchlist_count} 則）`;
  if (!news.length) {
    container.innerHTML = `<div class="empty-state">目前沒有符合條件的新聞</div>`;
    return;
  }

  container.innerHTML = news
    .slice(0, 25)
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

function renderAll(briefing) {
  state.briefing = briefing;
  state.mode = briefing.meta.mode;
  applyModeOrder(state.mode);
  renderMeta(briefing.meta);
  renderSummary(briefing.summary);
  const checkTitle = $("summaryChecklistTitle");
  if (checkTitle) {
    checkTitle.textContent = state.mode === "premarket" ? "盤前速讀觀察清單" : "盤後速讀觀察清單";
  }
  const chipsTitle = $("chipsSummaryTitle");
  if (chipsTitle) {
    chipsTitle.textContent = state.mode === "premarket"
      ? "前盤大盤籌碼：三大法人與融資融券"
      : "大盤籌碼：三大法人與融資融券";
  }
  renderGlobalMarket(briefing.global_market);
  renderMarketOverview(briefing.market);
  renderWatchlist(briefing.watchlist);
  renderChips(briefing.chips);
  renderSectors(briefing.market.sectors);
  renderMoverTable();
  renderNewsAndMops();
  if (state.daytradeScreen) {
    renderDaytradeScreen();
  }
}

/* ---------- Data Fetching ---------- */
async function loadBriefing({ mode = state.mode, refresh = false } = {}) {
  setLoading(true);
  try {
    let data;
    if (window.STATIC_MODE) {
      const targetMode = mode === "premarket" ? "premarket" : "postmarket";
      const res = await fetch(`./data/tw_${targetMode}.json`, { cache: "no-cache" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      data = await res.json();
    } else {
      const res = await fetch(`/api/briefing?mode=${encodeURIComponent(mode)}&refresh=${refresh ? "true" : "false"}&ai=true`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      data = await res.json();
    }
    renderAll(data);
    if (refresh) showToast(window.STATIC_MODE ? "靜態網頁版每日由 GitHub Actions 定時自動更新" : "已更新最新台股與美股資料");
  } catch (err) {
    showToast(`載入失敗：${err.message}`, 3500);
  } finally {
    setLoading(false);
  }
}

/* ---------- Watchlist Actions ---------- */
async function addToWatchlist(code, name = "", note = "") {
  const cleanCode = code.trim().toUpperCase();
  if (!cleanCode) return;
  try {
    const res = await fetch("/api/watchlist", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: cleanCode, name, note }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    showToast(`已將 ${cleanCode} ${name} 加入自選股`);
    await loadBriefing({ mode: state.mode, refresh: false });
  } catch (err) {
    showToast(`加入失敗：${err.message}`);
  }
}

async function removeFromWatchlist(code) {
  try {
    const res = await fetch(`/api/watchlist/${encodeURIComponent(code)}`, { method: "DELETE" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    showToast(`已移除自選股 ${code}`);
    await loadBriefing({ mode: state.mode, refresh: false });
  } catch (err) {
    showToast(`移除失敗：${err.message}`);
  }
}

/* ---------- Autocomplete ---------- */
async function queryStockAutocomplete(q) {
  const box = $("stockAutocomplete");
  if (!q.trim()) {
    box.classList.remove("open");
    return;
  }
  try {
    const res = await fetch(`/api/stocks/search?q=${encodeURIComponent(q.trim())}`);
    const data = await res.json();
    const list = data.results || [];
    if (!list.length) {
      box.classList.remove("open");
      return;
    }
    box.innerHTML = list
      .map(
        (s) => `
        <div class="autocomplete-item" data-ac-code="${escapeHtml(s.code)}" data-ac-name="${escapeHtml(s.name)}">
          <span><strong class="mono">${escapeHtml(s.code)}</strong> ${escapeHtml(s.name)} <span class="badge">${escapeHtml(s.market)}</span></span>
          <span class="mono ${clsSign(s.change_pct)}">${fmtNum(s.close, 2)} (${fmtSigned(s.change_pct, 2, "%")})</span>
        </div>`
      )
      .join("");
    box.classList.add("open");
  } catch {
    box.classList.remove("open");
  }
}

/* ---------- Export & Push ---------- */
async function copyMarkdownReport() {
  try {
    const res = await fetch(`/api/export/markdown?mode=${encodeURIComponent(state.mode)}`);
    const text = await res.text();
    await navigator.clipboard.writeText(text);
    showToast("已複製 Markdown 日報到剪貼簿！");
  } catch {
    window.open(`/api/export/markdown?mode=${encodeURIComponent(state.mode)}`, "_blank");
  }
}

async function downloadMarkdownReport() {
  const res = await fetch(`/api/export/markdown?mode=${encodeURIComponent(state.mode)}&save=true`);
  const text = await res.text();
  const blob = new Blob([text], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  const dateStr = state.briefing?.meta?.trading_date || "today";
  a.href = url;
  a.download = `twstock_${dateStr}_${state.mode}.md`;
  a.click();
  URL.revokeObjectURL(url);
  showToast("已下載並儲存 Markdown 日報");
}

async function triggerPush() {
  try {
    const res = await fetch("/api/notify/send", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: state.mode }),
    });
    const data = await res.json();
    if (!res.ok) {
      showToast(data.detail || "推播失敗，請先設定通知管道", 3600);
      if (res.status === 400) openSettingsDrawer();
      return;
    }
    const summary = (data.results || []).map((r) => `${r.channel}:${r.ok ? "成功" : "失敗"}`).join("、");
    showToast(`推播完成（${summary}）`, 3200);
  } catch (err) {
    showToast(`推播發生錯誤：${err.message}`, 3500);
  }
}

/* ---------- Settings Drawer ---------- */
async function openSettingsDrawer() {
  $("drawerBackdrop").classList.add("open");
  $("settingsDrawer").classList.add("open");
  try {
    const res = await fetch("/api/settings");
    const s = await res.json();
    $("aiProvider").value = s.ai?.provider || "none";
    $("geminiApiKey").value = s.ai?.gemini_api_key || "";
    $("geminiModel").value = s.ai?.gemini_model || "gemini-2.5-flash";
    $("openaiApiKey").value = s.ai?.openai_api_key || "";
    $("openaiModel").value = s.ai?.openai_model || "gpt-4o-mini";

    $("discordWebhook").value = s.notifications?.discord_webhook_url || "";
    $("telegramToken").value = s.notifications?.telegram_bot_token || "";
    $("telegramChatId").value = s.notifications?.telegram_chat_id || "";
    $("lineToken").value = s.notifications?.line_channel_access_token || "";
    $("lineUserId").value = s.notifications?.line_user_id || "";
    $("smtpUser").value = s.notifications?.smtp_user || "";
    $("smtpPassword").value = s.notifications?.smtp_password || "";
    $("smtpTo").value = s.notifications?.smtp_to || "";
    $("smtpHost").value = s.notifications?.smtp_host || "smtp.gmail.com";

    $("schedEnabled").checked = Boolean(s.schedule?.enabled);
    $("schedPreTime").value = s.schedule?.premarket_time || "08:15";
    $("schedPostTime").value = s.schedule?.postmarket_time || "15:30";
    $("schedPush").checked = s.schedule?.push_on_schedule !== false;
  } catch (err) {
    showToast(`讀取設定失敗：${err.message}`);
  }
}

function closeSettingsDrawer() {
  $("drawerBackdrop").classList.remove("open");
  $("settingsDrawer").classList.remove("open");
}

async function saveSettingsFromDrawer() {
  const payload = {
    ai: {
      provider: $("aiProvider").value,
      gemini_api_key: $("geminiApiKey").value.trim(),
      gemini_model: $("geminiModel").value.trim() || "gemini-2.5-flash",
      openai_api_key: $("openaiApiKey").value.trim(),
      openai_model: $("openaiModel").value.trim() || "gpt-4o-mini",
    },
    notifications: {
      discord_webhook_url: $("discordWebhook").value.trim(),
      telegram_bot_token: $("telegramToken").value.trim(),
      telegram_chat_id: $("telegramChatId").value.trim(),
      line_channel_access_token: $("lineToken").value.trim(),
      line_user_id: $("lineUserId").value.trim(),
      smtp_user: $("smtpUser").value.trim(),
      smtp_password: $("smtpPassword").value.trim(),
      smtp_to: $("smtpTo").value.trim(),
      smtp_host: $("smtpHost").value.trim() || "smtp.gmail.com",
    },
    schedule: {
      enabled: $("schedEnabled").checked,
      premarket_time: $("schedPreTime").value || "08:15",
      postmarket_time: $("schedPostTime").value || "15:30",
      push_on_schedule: $("schedPush").checked,
    },
  };

  try {
    const res = await fetch("/api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    closeSettingsDrawer();
    showToast("設定已儲存，正在重新生成重點解讀…");
    await loadBriefing({ mode: state.mode, refresh: false });
  } catch (err) {
    showToast(`儲存設定失敗：${err.message}`);
  }
}

/* ---------- Event Wiring ---------- */
function bindEvents() {
  $("modePremarketBtn")?.addEventListener("click", () => loadBriefing({ mode: "premarket", refresh: false }));
  $("modePostmarketBtn")?.addEventListener("click", () => loadBriefing({ mode: "postmarket", refresh: false }));
  $("openSettingsBtn")?.addEventListener("click", openSettingsDrawer);
  $("closeSettingsBtn")?.addEventListener("click", closeSettingsDrawer);
  $("drawerBackdrop")?.addEventListener("click", closeSettingsDrawer);
  $("saveSettingsBtn")?.addEventListener("click", saveSettingsFromDrawer);
  $("testPushBtn")?.addEventListener("click", triggerPush);

  // Primary View Tabs (Overview / Value / Chips / News)
  $("primaryViewNav")?.addEventListener("click", (e) => {
    const btn = e.target.closest(".subnav-btn");
    if (!btn) return;
    switchPrimaryView(btn.dataset.view, { updateHash: true, scrollTop: true });
  });

  window.addEventListener("hashchange", () => {
    const hashView = window.location.hash.replace(/^#/, "");
    if (VALID_VIEWS.includes(hashView) && hashView !== state.activeView) {
      switchPrimaryView(hashView, { updateHash: false, scrollTop: true });
    }
  });

  // Mover tabs
  $("moverTabs")?.addEventListener("click", (e) => {
    const btn = e.target.closest(".tab-btn");
    if (!btn) return;
    $("moverTabs").querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    state.activeMoverTab = btn.dataset.tab;
    renderMoverTable();
  });

  // News tabs
  $("newsTabs")?.addEventListener("click", (e) => {
    const btn = e.target.closest(".tab-btn");
    if (!btn) return;
    $("newsTabs").querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    state.activeNewsTab = btn.dataset.tab;
    renderNewsAndMops();
  });

  $("newsSearchInput")?.addEventListener("input", (e) => {
    state.newsQuery = e.target.value;
    renderNewsAndMops();
  });

  // Watchlist search & add (local server mode)
  $("stockSearchInput")?.addEventListener("input", (e) => {
    state.selectedSuggestionName = "";
    clearTimeout(state.searchTimer);
    state.searchTimer = setTimeout(() => queryStockAutocomplete(e.target.value), 180);
  });

  $("stockAutocomplete")?.addEventListener("click", (e) => {
    const item = e.target.closest(".autocomplete-item");
    if (!item) return;
    $("stockSearchInput").value = item.dataset.acCode;
    state.selectedSuggestionName = item.dataset.acName;
    $("stockAutocomplete").classList.remove("open");
    $("stockNoteInput").focus();
  });

  document.addEventListener("click", (e) => {
    if (!e.target.closest(".search-wrap")) {
      $("stockAutocomplete")?.classList.remove("open");
    }
  });

  $("watchlistAddForm")?.addEventListener("submit", (e) => {
    e.preventDefault();
    const raw = $("stockSearchInput").value.trim();
    if (!raw) return;
    const code = raw.split(/\s+/)[0];
    const note = $("stockNoteInput").value.trim();
    addToWatchlist(code, state.selectedSuggestionName, note);
    $("stockSearchInput").value = "";
    $("stockNoteInput").value = "";
    state.selectedSuggestionName = "";
    $("stockAutocomplete").classList.remove("open");
  });

  // Delegated quick-add & remove watchlist buttons
  document.addEventListener("click", (e) => {
    const remBtn = e.target.closest("[data-remove-code]");
    if (remBtn) {
      removeFromWatchlist(remBtn.dataset.removeCode);
      return;
    }
    const addBtn = e.target.closest("[data-quick-add]");
    if (addBtn && !addBtn.disabled) {
      addToWatchlist(addBtn.dataset.quickAdd, addBtn.dataset.quickName || "");
    }
  });

  // Keyboard shortcuts: 1-4 switch tabs, / search news, Esc close drawer
  document.addEventListener("keydown", (e) => {
    if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) return;
    if (e.key === "1") {
      switchPrimaryView("overview", { updateHash: true, scrollTop: true });
    } else if (e.key === "2") {
      switchPrimaryView("value", { updateHash: true, scrollTop: true });
    } else if (e.key === "3") {
      switchPrimaryView("chips", { updateHash: true, scrollTop: true });
    } else if (e.key === "4") {
      switchPrimaryView("news", { updateHash: true, scrollTop: true });
    } else if (e.key === "/") {
      e.preventDefault();
      switchPrimaryView("news", { updateHash: true, scrollTop: false });
      $("newsSearchInput")?.focus();
    } else if (e.key === "Escape") {
      closeSettingsDrawer();
    }
  });
}

function fmtMarketCapYi(yi) {
  if (!yi || Number.isNaN(Number(yi))) return "";
  const n = Number(yi);
  if (n >= 10000) return `${(n / 10000).toFixed(1)}兆`;
  return `${Math.round(n).toLocaleString("en-US")}億`;
}

const VALUE_TAB_HINTS = {
  buffett_picks:
    "<strong>順勢價值核心（限市值 ≥ 500 億、日成交 ≥ 5 億、上市櫃滿 3 年）</strong>：低於自身 3 年常態本益比 × 營收與法人估明年 EPS 未衰退 × 防接刀趨勢過濾。滑鼠移至內在價、PE 或趨勢標籤可查看完整拆解。",
  garp_picks:
    "<strong>主流成長 GARP（限市值 ≥ 500 億、日成交 ≥ 5 億、上市櫃滿 3 年）</strong>：高 ROE（≥ 15%）× 法人估明年 EPS 雙位數成長（≥ 12%）× 前瞻 PEG ≤ 1.25 或低於常態 PE × 避開破年線空頭股。",
  moat_watchlist:
    "<strong>護城河等回檔（限市值 ≥ 500 億、日成交 ≥ 5 億、上市櫃滿 3 年）</strong>：基本面品質分 ≥ 36 且趨勢健康的一線龍頭，目前價位接近合理價（安全邊際 -15% ~ +10%），適合列入回檔觀察名單。",
};

function renderTrendBadge(x) {
  const lbl = x.trend_label || "中性";
  const clsMap = {
    多頭強勢: "badge-trend-strong",
    站穩年線: "badge-trend-steady",
    站回季線: "badge-trend-reclaim",
    多頭拉回: "badge-trend-pullback",
  };
  const badgeCls = clsMap[lbl] || "";

  let subText = "";
  if (x.ma200_diff_pct != null) {
    subText = `年線 ${fmtSigned(x.ma200_diff_pct, 0, "%")}`;
  } else if (x.mom_6m_pct != null) {
    subText = `6月 ${fmtSigned(x.mom_6m_pct, 0, "%")}`;
  } else if (x.ret_52w_pct != null) {
    subText = `52W ${fmtSigned(x.ret_52w_pct, 0, "%")}`;
  }

  const tip = [
    x.ma50_diff_pct != null ? `距季線(50D) ${fmtSigned(x.ma50_diff_pct, 1, "%")}` : null,
    x.ma200_diff_pct != null ? `距年線(200D) ${fmtSigned(x.ma200_diff_pct, 1, "%")}` : null,
    x.ret_52w_pct != null ? `近52週 ${fmtSigned(x.ret_52w_pct, 1, "%")}` : null,
    x.from_52w_high_pct != null ? `距52週高點 ${fmtSigned(x.from_52w_high_pct, 1, "%")}` : null,
    x.mom_6m_pct != null ? `近6月動能 ${fmtSigned(x.mom_6m_pct, 1, "%")}` : null,
  ]
    .filter(Boolean)
    .join("｜");

  return `
    <div title="${escapeHtml(tip || "無趨勢明細")}">
      <span class="badge ${badgeCls}">${escapeHtml(lbl)}</span>
      ${subText ? `<div class="section-sub mono" style="font-size:11px;margin-top:2px;">${escapeHtml(subText)}</div>` : ""}
    </div>`;
}

function renderValueScreenTable() {
  const data = state.valueScreen;
  const tbody = $("valueTableBody");
  if (!data) return;

  if (!["buffett_picks", "garp_picks", "moat_watchlist"].includes(state.activeValueTab)) {
    state.activeValueTab = "buffett_picks";
  }

  const meta = data.meta || {};
  const blockedKnives = meta.filtered_falling_knives_count || 0;
  const blockedPeak = meta.filtered_peak_cycle_count || 0;
  $("valueMetaSub").textContent =
    `財報 ${meta.financial_period || ""}｜主流順勢池 ${meta.trend_ok_pool_count || meta.mainstream_pool_count || 0} 檔 → 低估精選 ${meta.undervalued_count || 0} 檔（已自動攔截 ${blockedKnives} 檔空頭落刀）`;

  const hintEl = $("valueMethodHint");
  if (hintEl && VALUE_TAB_HINTS[state.activeValueTab]) {
    hintEl.innerHTML = `<span>${VALUE_TAB_HINTS[state.activeValueTab]}</span>`;
  }

  // Update primary nav badge
  const valBadge = $("navBadgeValue");
  if (valBadge && meta.undervalued_count > 0) {
    valBadge.textContent = meta.undervalued_count;
    valBadge.style.display = "inline-flex";
  }

  // Render Value KPI Summary Strip
  const kpiStrip = $("valueKpiStrip");
  if (kpiStrip) {
    kpiStrip.innerHTML = `
      <div class="kpi-pill-card">
        <div class="kpi-pill-label">順勢低估精選</div>
        <div class="kpi-pill-value up">${meta.undervalued_count || 0} 檔</div>
        <div class="kpi-pill-sub">主流順勢池 ${meta.trend_ok_pool_count || meta.mainstream_pool_count || 0} 檔（MoS ≥ ${meta.min_mos_pct || 12}%）</div>
      </div>
      <div class="kpi-pill-card">
        <div class="kpi-pill-label">防接刀自動攔截</div>
        <div class="kpi-pill-value">${blockedKnives} 檔</div>
        <div class="kpi-pill-sub">破年線弱勢排除 · 另濾除景氣高峰 ${blockedPeak} 檔</div>
      </div>
      <div class="kpi-pill-card">
        <div class="kpi-pill-label">常態 PE / 法人 EPS 覆蓋</div>
        <div class="kpi-pill-value">${(meta.hist_pe_covered_count || 0).toLocaleString("en-US")} / ${(meta.analyst_est_covered_count || 0).toLocaleString("en-US")}</div>
        <div class="kpi-pill-sub">上市櫃 3 年中位數 ＋ 主流股今明年預估</div>
      </div>
      <div class="kpi-pill-card">
        <div class="kpi-pill-label">財報與資料基準</div>
        <div class="kpi-pill-value" style="font-size:17px;">${escapeHtml(meta.financial_period || "--")}</div>
        <div class="kpi-pill-sub">資料日 ${escapeHtml(meta.market_date || "--")}</div>
      </div>
    `;
  }

  const rows = data[state.activeValueTab] || [];
  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="11" class="empty-state">此分類目前無符合條件標的</td></tr>`;
    return;
  }

  tbody.innerHTML = rows
    .map((x) => {
      const v = x.valuations || {};
      const s = x.scores || {};
      const watched = state.watchlistCodes.has(x.code);
      const otcTag = x.market === "TPEX" ? `<span class="mkt-pill-otc" title="上櫃 (TPEx)">櫃</span>` : "";
      const warnTag = (x.warnings && x.warnings.length)
        ? `<span class="badge badge-watch" title="${escapeHtml(x.warnings.join("；"))}">留意</span>`
        : "";
      const mosCls = v.margin_of_safety_pct >= 15 ? "up" : "flat";

      const normalPe = (x.has_reliable_hist_pe && x.hist_pe_median) ? x.hist_pe_median : (v.normal_pe_ref || v.fair_pe_used);
      const normalSuffix = (x.has_reliable_hist_pe && x.hist_pe_median) ? "" : "*";
      const fwdPe = x.forward_pe || x.pe;
      const vsHist = Number(x.pe_vs_hist_pct ?? 0);
      const vsCls = vsHist <= -15 ? "up" : vsHist >= 10 ? "down" : "flat";
      const peTip = [
        `TTM PE ${fmtNum(x.pe, 1)}x`,
        x.pe_cy ? `今年估PE ${fmtNum(x.pe_cy, 1)}x` : null,
        x.pe_ny ? `明年估PE ${fmtNum(x.pe_ny, 1)}x` : null,
        (x.hist_pe_p25 && x.hist_pe_p75) ? `3年PE區間 ${fmtNum(x.hist_pe_p25, 1)}~${fmtNum(x.hist_pe_p75, 1)}x` : null,
        `PB ${fmtNum(x.pb, 2)}x`,
        x.dividend_yield ? `殖利率 ${fmtNum(x.dividend_yield, 1)}%` : null,
      ].filter(Boolean).join("｜");

      const hasEst = (x.eps_cy !== null && x.eps_cy !== undefined) || (x.eps_ny !== null && x.eps_ny !== undefined);
      const pegPart = x.forward_peg != null
        ? `<span class="${x.forward_peg <= 1.0 ? "up" : "flat"}" style="font-weight:${x.forward_peg <= 1.0 ? "600" : "400"};">PEG ${fmtNum(x.forward_peg, 2)}</span>`
        : "";
      const growthPart = x.eps_growth_ny_pct != null
        ? `<span class="${clsSign(x.eps_growth_ny_pct)}">${fmtSigned(x.eps_growth_ny_pct, 0, "%")}</span>`
        : "";
      const epsSub = [growthPart, pegPart].filter(Boolean).join(" · ");
      const epsCell = hasEst
        ? `<div>${x.eps_cy != null ? fmtNum(x.eps_cy, 1) : "--"} / <strong>${x.eps_ny != null ? fmtNum(x.eps_ny, 1) : "--"}</strong></div>${
            epsSub ? `<div class="section-sub mono" style="font-size:11px;">${epsSub}</div>` : ""
          }`
        : `<span class="section-sub">TTM ${fmtNum(x.conservative_eps, 1)}</span>`;

      const ivTip = [
        `常態PE估 ${fmtNum(v.v_pe, 1)}`,
        v.v_fwd_ny ? `明年法人估 ${fmtNum(v.v_fwd_ny, 1)}` : null,
        `常態PB估 ${fmtNum(v.v_pb, 1)}`,
        `葛拉漢 ${fmtNum(v.v_graham, 1)}`,
        v.v_div ? `殖利率底 ${fmtNum(v.v_div, 1)}` : null,
      ].filter(Boolean).join(" / ");

      const mcapStr = fmtMarketCapYi(x.market_cap_yi);

      return `
        <tr>
          <td>
            <div class="stock-cell">
              <span class="stock-code">${escapeHtml(x.code)}</span>
              <span class="stock-name">${escapeHtml(x.name)}</span>
              ${otcTag}${warnTag}
            </div>
          </td>
          <td>
            <div><span class="section-sub">${escapeHtml(x.industry)}</span></div>
            ${mcapStr ? `<div class="section-sub mono" style="font-size:11px;">市值 ${escapeHtml(mcapStr)}</div>` : ""}
          </td>
          <td class="num">${fmtNum(x.price, 1)}</td>
          <td class="num" style="font-weight:700;" title="${escapeHtml(ivTip)}">${fmtNum(v.intrinsic_value, 1)}</td>
          <td class="num ${mosCls}" style="font-weight:700;">${fmtNum(v.margin_of_safety_pct, 1)}%</td>
          <td class="num" title="${escapeHtml(peTip)}">
            <div><strong>${fmtNum(fwdPe, 1)}</strong> / ${fmtNum(normalPe, 1)}${normalSuffix}</div>
            <div class="section-sub ${vsCls}" style="font-size:11px;">${fmtSigned(vsHist, 0, "%")} vs常態</div>
          </td>
          <td class="num">${epsCell}</td>
          <td>${renderTrendBadge(x)}</td>
          <td class="num">
            <div>${fmtNum(x.roe_pct, 1)}%</div>
            <div class="section-sub ${clsSign(x.rev_ytd_yoy_pct)}" style="font-size:11px;">營收 ${fmtSigned(x.rev_ytd_yoy_pct, 1, "%")}</div>
          </td>
          <td class="num"><strong>${fmtNum(s.total, 1)}</strong> <span class="section-sub">(${fmtNum(s.quality, 0)}/${fmtNum(s.valuation, 0)})</span></td>
          <td class="num local-only">
            <button class="btn btn-sm ${watched ? "btn-ghost" : ""}" data-quick-add="${escapeHtml(x.code)}" data-quick-name="${escapeHtml(x.name)}" ${watched ? "disabled" : ""}>
              ${watched ? "已追蹤" : "+ 追蹤"}
            </button>
          </td>
        </tr>
      `;
    })
    .join("");
}

async function loadValueScreen(refresh = false) {
  try {
    const url = window.STATIC_MODE ? "./data/tw_value.json" : `/api/value-screen?refresh=${refresh ? "true" : "false"}`;
    const res = await fetch(url, { cache: "no-cache" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    state.valueScreen = await res.json();
    renderValueScreenTable();
  } catch (err) {
    $("valueMetaSub").textContent = `價值選股載入失敗：${err.message}`;
  }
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

function renderChipScreen() {
  const data = state.chipScreen;
  if (!data) return;

  const meta = data.meta || {};
  const rangeStr = (meta.dates && meta.dates.length >= 2)
    ? `${meta.dates[meta.dates.length - 1]} ~ ${meta.dates[0]}`
    : (meta.latest_date || "");
  const topN = meta.mainstream_top_n || 150;
  const cutYi = meta.mainstream_cutoff_yi ? fmtNum(meta.mainstream_cutoff_yi, 1) : "3.0";
  $("chipScreenMetaSub").textContent =
    `區間 ${rangeStr}（近 ${meta.window_days || 5} 交易日）｜限成交值前 ${topN} 大主流股（≥${cutYi} 億，共 ${meta.mainstream_scanned || 0} 檔）｜價值共振 ${meta.confluence_count || 0} 檔`;

  const chipBadge = $("navBadgeChips");
  if (chipBadge && meta.confluence_count > 0) {
    chipBadge.textContent = meta.confluence_count;
    chipBadge.style.display = "inline-flex";
  }

  // Render 5-day sector money flow bars
  const inflows = data.sector_money_flow?.inflow_top || [];
  const outflows = data.sector_money_flow?.outflow_top || [];
  const maxFlow = Math.max(
    1,
    ...inflows.map((s) => Math.abs(s.total_5d_yi)),
    ...outflows.map((s) => Math.abs(s.total_5d_yi))
  );
  const renderFlowBars = (items, isIn) =>
    items
      .slice(0, 6)
      .map((s) => {
        const w = Math.min(100, (Math.abs(s.total_5d_yi) / maxFlow) * 100);
        return `
          <div class="sector-row" title="外資 ${fmtSigned(s.foreign_5d_yi, 1, '億')} / 投信 ${fmtSigned(s.trust_5d_yi, 1, '億')}">
            <span class="sector-name">${escapeHtml(s.industry)}</span>
            <div class="sector-track">
              <div class="${isIn ? "sector-fill-up" : "sector-fill-down"}" style="width:${w.toFixed(1)}%"></div>
            </div>
            <span class="num ${clsSign(s.total_5d_yi)}" style="text-align:right;font-weight:600;">${fmtSigned(s.total_5d_yi, 1, "億")}</span>
          </div>`;
      })
      .join("");

  $("chipFlowInTop").innerHTML = renderFlowBars(inflows, true) || `<div class="empty-state">無資料</div>`;
  $("chipFlowOutTop").innerHTML = renderFlowBars(outflows, false) || `<div class="empty-state">無資料</div>`;

  // Render selected bucket table
  const tab = state.activeChipScreenTab;
  const isValTab = tab === "value_chip_confluence";
  const isOutflowTab = tab === "inst_outflow_5d";
  const col5Head = $("chipCol5Head");
  if (col5Head) {
    col5Head.textContent = isValTab ? "內在價(折價)" : "收盤漲跌";
  }

  const rows = data[tab] || [];
  const tbody = $("chipScreenBody");
  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="11" class="empty-state">此主流籌碼池目前無符合條件標的</td></tr>`;
    return;
  }

  tbody.innerHTML = rows
    .map((x) => {
      const watched = state.watchlistCodes.has(x.code);
      const rankHtml = x.turnover_rank ? `<span class="rank-pill">#${x.turnover_rank}</span>` : "";
      const tvCell = `<span class="mono">${fmtNum(x.trade_value_yi, 1)}億</span>${rankHtml}`;
      const col5Cell = isValTab
        ? (x.value
            ? `<span class="mono">${fmtNum(x.value.intrinsic_value, 1)}</span> <span class="num ${x.value.margin_of_safety_pct >= 10 ? "up" : "flat"}" style="font-size:12px;">(${fmtNum(x.value.margin_of_safety_pct, 1)}%)</span>`
            : `<span class="section-sub">—</span>`)
        : `<span class="num ${clsSign(x.change_pct)}" style="font-weight:600;">${fmtSigned(x.change_pct, 2, "%")}</span>`;

      const badgeCls = (s) => {
        if (isOutflowTab || s.includes("賣") || s.includes("撤退")) return "badge-sell";
        if (s.includes("土洋") || s.includes("融資減")) return "badge-watch";
        return "badge-tag";
      };
      const sigHtml = (x.signals || [])
        .slice(0, 2)
        .map((s) => `<span class="badge ${badgeCls(s)}">${escapeHtml(s)}</span>`)
        .join(" ");
      const marginCls = x.margin_diff < 0 ? "up" : x.margin_diff > 200 ? "down" : "flat";
      const otcTag = x.market === "TPEX" ? `<span class="mkt-pill-otc" title="上櫃 (TPEx)">櫃</span>` : "";
      return `
        <tr>
          <td>
            <div class="stock-cell">
              <span class="stock-code">${escapeHtml(x.code)}</span>
              <span class="stock-name">${escapeHtml(x.name)}</span>
              ${otcTag}
            </div>
          </td>
          <td><span class="section-sub">${escapeHtml(x.industry)}</span></td>
          <td class="num ${clsSign(x.change_pct)}">${fmtNum(x.price, 1)}</td>
          <td class="num">${tvCell}</td>
          <td class="num">${col5Cell}</td>
          <td class="num ${clsSign(x.foreign_5d_yi)}">${fmtSigned(x.foreign_5d_yi, 1)}</td>
          <td class="num ${clsSign(x.trust_5d_yi)}">${fmtSigned(x.trust_5d_yi, 1)}</td>
          <td class="num ${clsSign(x.total_5d_yi)}" style="font-weight:700;">${fmtSigned(x.total_5d_yi, 1)}</td>
          <td class="num ${marginCls}">${fmtIntSigned(x.margin_diff)}張</td>
          <td class="signals-cell">${sigHtml || `<span class="section-sub">—</span>`}</td>
          <td class="num local-only">
            <button class="btn btn-sm ${watched ? "btn-ghost" : ""}" data-quick-add="${escapeHtml(x.code)}" data-quick-name="${escapeHtml(x.name)}" ${watched ? "disabled" : ""}>
              ${watched ? "已追蹤" : "+ 追蹤"}
            </button>
          </td>
        </tr>`;
    })
    .join("");
}

function renderThemeScreen() {
  const data = state.themeScreen;
  if (!data) return;
  const meta = data.meta || {};
  const themes = data.themes || [];
  const topTheme = themes[0] || null;
  const strongNames = meta.strong_themes || [];

  const themeBadge = $("navBadgeThemes");
  if (themeBadge && (meta.strong_theme_count || 0) > 0) {
    themeBadge.textContent = meta.strong_theme_count;
    themeBadge.style.display = "inline-flex";
  }

  const kpiStrip = $("themeKpiStrip");
  if (kpiStrip) {
    kpiStrip.innerHTML = `
      <div class="kpi-pill-card">
        <div class="kpi-pill-label">第一強勢領漲族群</div>
        <div class="kpi-pill-value up" style="font-size:20px;">${topTheme ? escapeHtml(topTheme.theme) : "--"}</div>
        <div class="kpi-pill-sub">${topTheme ? `20D ${fmtSigned(topTheme.ret_20d, 1, "%")}｜超額大盤 ${fmtSigned(topTheme.rs_20d, 1, "%")}` : "計算中"}</div>
      </div>
      <div class="kpi-pill-card">
        <div class="kpi-pill-label">達標強勢族群</div>
        <div class="kpi-pill-value up">${meta.strong_theme_count || 0} / ${meta.themes_scanned || 17}</div>
        <div class="kpi-pill-sub">${strongNames.length ? escapeHtml(strongNames.join("、")) : "目前盤面全面整理"}</div>
      </div>
      <div class="kpi-pill-card">
        <div class="kpi-pill-label">大盤基準位階</div>
        <div class="kpi-pill-value ${clsSign(meta.taiex_ret_20d || 0)}" style="font-size:18px;">${meta.taiex_close ? fmtNum(meta.taiex_close, 0) : "--"}</div>
        <div class="kpi-pill-sub">20D ${fmtSigned(meta.taiex_ret_20d, 1, "%")}｜${escapeHtml(meta.taiex_regime || "")}</div>
      </div>
      <div class="kpi-pill-card">
        <div class="kpi-pill-label">策略風控紀律（9Y回測）</div>
        <div class="kpi-pill-value" style="font-size:17px;">-10%停損 / -18%移停</div>
        <div class="kpi-pill-sub">Top-3強勢族群突破 9Y +1002% vs 0050 +485%</div>
      </div>
    `;
  }

  const subEl = $("themeLeadersMetaSub");
  if (subEl) {
    subEl.textContent = `資料時間 ${meta.fetched_at || "--"}（上市櫃法人籌碼 ${meta.chip_date || "--"}）｜僅從前 3 大強勢族群挑股，乖離 >18% 自動警示不追高`;
  }

  // 1. Render Leaders Table (trend_leaders or breakout_leaders)
  const activeTab = state.activeThemeLeaderTab || "trend_leaders";
  const rows = data[activeTab] || [];
  const lBody = $("themeLeadersBody");
  if (lBody) {
    if (!rows.length) {
      lBody.innerHTML = `<tr><td colspan="10" class="empty-state">${activeTab === "breakout_leaders" ? "今日尚無完全符合「多頭排列＋20D放量突破＋乖離≤18%＋法人買超」的新買點（可切至「強勢族群領頭羊」追蹤觀察）" : "目前無符合條件標的"}</td></tr>`;
    } else {
      lBody.innerHTML = rows
        .map((r) => {
          const watched = state.watchlistCodes.has(r.code);
          const otcTag = r.market === "TPEX" ? `<span class="mkt-pill-otc" title="上櫃 (TPEx)">櫃</span>` : "";
          const rp = r.risk_plan || {};
          const tagCls = r.action_tier <= 2 ? "badge-watch" : (r.action_tier === 5 ? "badge-sell" : "badge-tag");
          const biasCls = r.bias_ma20 > 18 ? "down" : (r.bias_ma20 > 0 ? "up" : "flat");
          return `
            <tr>
              <td>
                <div class="stock-cell">
                  <span class="stock-code">${escapeHtml(r.code)}</span>
                  <span class="stock-name">${escapeHtml(r.name)}</span>
                  ${otcTag}
                </div>
              </td>
              <td><span class="badge badge-tag">${escapeHtml(r.theme)}</span></td>
              <td class="num ${clsSign(r.change_pct)}" style="font-weight:600;">${fmtNum(r.price, 1)}</td>
              <td class="num">
                <span class="${clsSign(r.ret_20d)}" style="font-weight:700;">${fmtSigned(r.ret_20d, 1, "%")}</span>
                <span class="section-sub">(${fmtSigned(r.rs_20d, 1, "%")})</span>
              </td>
              <td class="num ${biasCls}">${fmtSigned(r.bias_ma20, 1, "%")}</td>
              <td class="num">${fmtNum(r.avg_val_yi, 1)}億</td>
              <td class="num ${clsSign(r.inst_5d_lots)}" style="font-weight:600;">${fmtIntSigned(r.inst_5d_lots)}</td>
              <td><span class="badge ${tagCls}">${escapeHtml(r.action_tag)}</span></td>
              <td class="num" title="初始停損(-10%): ${fmtNum(rp.stop_loss, 1)} / 獲利+20%保本觸發: ${fmtNum(rp.breakeven_trigger, 1)} / 高點-18%移動停利: ${fmtNum(rp.trail_stop, 1)}">
                <span class="mono">${fmtNum(rp.stop_loss, 1)}</span> / <span class="mono">${fmtNum(rp.trail_stop, 1)}</span>
              </td>
              <td class="num local-only">
                <button class="btn btn-sm ${watched ? "btn-ghost" : ""}" data-quick-add="${escapeHtml(r.code)}" data-quick-name="${escapeHtml(r.name)}" ${watched ? "disabled" : ""}>
                  ${watched ? "已追蹤" : "+ 追蹤"}
                </button>
              </td>
            </tr>`;
        })
        .join("");
    }
  }

  // 2. Render 17-Theme Radar Table
  const rBody = $("themeRadarBody");
  if (rBody) {
    if (!themes.length) {
      rBody.innerHTML = `<tr><td colspan="10" class="empty-state">尚無族群強弱資料</td></tr>`;
    } else {
      rBody.innerHTML = themes
        .map((t) => {
          const rowCls = t.is_strong ? "theme-row-strong" : "";
          const badgeCls = t.is_strong ? "badge-watch" : (t.rs_20d > 0 ? "badge-tag" : "");
          const moversHtml = (t.top_movers || [])
            .map((m) => `<span class="theme-mover-chip">${escapeHtml(m.code)} ${escapeHtml(m.name)} <strong class="${clsSign(m.ret_20d)}">${fmtSigned(m.ret_20d, 0, "%")}</strong></span>`)
            .join(" ");
          return `
            <tr class="${rowCls}">
              <td class="num" style="font-weight:700;">#${t.rank}</td>
              <td>
                <div class="stock-cell" style="flex-direction:column;align-items:flex-start;gap:2px;">
                  <span style="font-weight:700;">${escapeHtml(t.theme)} <span class="section-sub">(${t.stock_count}檔)</span></span>
                  <span class="section-sub" style="font-size:11.5px;">${escapeHtml(t.description || "")}</span>
                </div>
              </td>
              <td><span class="badge ${badgeCls}">${escapeHtml(t.status_label)}</span></td>
              <td class="num ${clsSign(t.ret_20d)}" style="font-weight:700;">${fmtSigned(t.ret_20d, 1, "%")}</td>
              <td class="num ${clsSign(t.rs_20d)}" style="font-weight:700;">${fmtSigned(t.rs_20d, 1, "%")}</td>
              <td class="num ${clsSign(t.rs_60d)}">${fmtSigned(t.rs_60d, 1, "%")}</td>
              <td class="num ${t.breadth_ma20_pct >= 60 ? "up" : ""}">${fmtNum(t.breadth_ma20_pct, 0)}%</td>
              <td class="num ${t.breadth_ma60_pct >= 50 ? "up" : ""}">${fmtNum(t.breadth_ma60_pct, 0)}%</td>
              <td class="num ${t.inst_breadth_5d_pct >= 55 ? "up" : ""}">${fmtNum(t.inst_breadth_5d_pct, 0)}%</td>
              <td class="theme-movers-cell">${moversHtml || "--"}</td>
            </tr>`;
        })
        .join("");
    }
  }
}

async function loadThemeScreen(refresh = false) {
  try {
    const url = window.STATIC_MODE ? "./data/tw_themes.json" : `/api/theme-screen?refresh=${refresh ? "true" : "false"}`;
    const res = await fetch(url, { cache: "no-cache" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    state.themeScreen = await res.json();
    renderThemeScreen();
  } catch (err) {
    if ($("themeLeadersMetaSub")) {
      $("themeLeadersMetaSub").textContent = `強勢族群資料載入失敗：${err.message}`;
    }
  }
}

async function loadChipScreen(refresh = false) {
  try {
    const url = window.STATIC_MODE ? "./data/tw_chips.json" : `/api/chip-screen?refresh=${refresh ? "true" : "false"}`;
    const res = await fetch(url, { cache: "no-cache" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    state.chipScreen = await res.json();
    renderChipScreen();
  } catch (err) {
    $("chipScreenMetaSub").textContent = `籌碼選股載入失敗：${err.message}`;
  }
}

function getTaipeiNowInfo() {
  try {
    const parts = new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Taipei",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).formatToParts(new Date());
    const map = Object.fromEntries(parts.map((p) => [p.type, p.value]));
    const dateStr = `${map.year}-${map.month}-${map.day}`;
    const hour = Number(map.hour || 0);
    const minute = Number(map.minute || 0);
    const utcDate = new Date(`${dateStr}T00:00:00Z`);
    return { dateStr, hour, minute, dow: utcDate.getUTCDay() }; // 0=Sun, 6=Sat
  } catch {
    return { dateStr: "", hour: 15, minute: 0, dow: 1 };
  }
}

function nextWeekdayIso(isoDate) {
  if (!isoDate || isoDate.length < 10) return "";
  const d = new Date(`${isoDate.slice(0, 10)}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return "";
  do {
    d.setUTCDate(d.getUTCDate() + 1);
  } while (d.getUTCDay() === 0 || d.getUTCDay() === 6);
  return d.toISOString().slice(0, 10);
}

function resolveDaytradeSessionDates(meta) {
  const baseDate = meta.base_close_date || meta.twse_dt_date || meta.tpex_dt_date || "";
  let targetDate = meta.target_session_date || "";
  const nowInfo = getTaipeiNowInfo();
  const today = nowInfo.dateStr;

  if (baseDate && (!targetDate || (today && targetDate < today))) {
    const isWeekdayToday = nowInfo.dow >= 1 && nowInfo.dow <= 5;
    const isBeforeClose = nowInfo.hour < 13 || (nowInfo.hour === 13 && nowInfo.minute < 30);
    if (today && today > baseDate && isWeekdayToday && isBeforeClose) {
      targetDate = today;
    } else {
      const anchor = today && today > baseDate ? today : baseDate;
      targetDate = nextWeekdayIso(anchor);
    }
  }

  const baseMd = baseDate.length >= 10 ? baseDate.slice(5) : "--";
  const targetMd = targetDate.length >= 10 ? targetDate.slice(5) : "";
  const isTodayTarget = Boolean(
    targetDate && today && targetDate === today && baseDate !== today && state.mode === "premarket"
  );
  return { baseDate, baseMd, targetDate, targetMd, isTodayTarget };
}

function renderDaytradeScreen() {
  const data = state.daytradeScreen;
  if (!data) return;

  const meta = data.meta || {};
  const { baseDate, baseMd, targetDate, targetMd, isTodayTarget } = resolveDaytradeSessionDates(meta);
  const dtBadge = $("navBadgeDaytrade");
  const topCnt = meta.top_picks_count || meta.verified_count || 0;
  if (dtBadge && topCnt > 0) {
    dtBadge.textContent = topCnt;
    dtBadge.style.display = "inline-flex";
  }

  const sessionPrefix = isTodayTarget
    ? `今日 (${targetMd}) `
    : (targetMd ? `次日 (${targetMd}) ` : "次一交易日 ");

  const kpiStrip = $("daytradeKpiStrip");
  if (kpiStrip) {
    kpiStrip.innerHTML = `
      <div class="kpi-pill-card">
        <div class="kpi-pill-label">上市 / 上櫃當沖成交比重</div>
        <div class="kpi-pill-value" style="font-size:19px;">${fmtNum(meta.twse_dt_ratio_pct, 1)}% / ${fmtNum(meta.tpex_dt_ratio_pct, 1)}%</div>
        <div class="kpi-pill-sub">基準收盤日 ${escapeHtml(baseDate || "--")}｜官方核可 ${fmtNum(meta.eligible_universe || 0, 0)} 檔</div>
      </div>
      <div class="kpi-pill-card">
        <div class="kpi-pill-label">${escapeHtml(sessionPrefix)}多空方向分布（全具回測）</div>
        <div class="kpi-pill-value" style="font-size:18px;">
          <span class="up">做多 ${meta.long_dir_count || 0}</span> / <span class="down">做空 ${meta.short_dir_count || 0}</span>
        </div>
        <div class="kpi-pill-sub">依 ${escapeHtml(baseMd)} 收盤篩選｜含雙向 ${meta.dual_dir_count || 0} 檔・共 ${meta.verified_count || 0} 檔</div>
      </div>
      <div class="kpi-pill-card">
        <div class="kpi-pill-label">做空主力 / 做多主力池</div>
        <div class="kpi-pill-value" style="font-size:18px;">${meta.gap_fail_short_count || 0} / ${meta.oversold_panic_long_count || 0} 檔</div>
        <div class="kpi-pill-sub">開高轉弱空(S_B/S_E) ｜ 超賣急殺多(L_3/L_B)</div>
      </div>
      <div class="kpi-pill-card">
        <div class="kpi-pill-label">3Y 真實盤中回測（含稅費）</div>
        <div class="kpi-pill-value up" style="font-size:19px;">+167.3%</div>
        <div class="kpi-pill-sub">MDD -10.2%｜Sharpe 2.13｜滑價壓測 +83.0%</div>
      </div>
    `;
  }

  const subEl = $("daytradeMetaSub");
  if (subEl) {
    const updatedMdHm = (meta.fetched_at || "").length >= 16 ? meta.fetched_at.slice(5, 16) : (meta.fetched_at || "--");
    if (isTodayTarget) {
      subEl.textContent = `盤前早報｜資料基準：${baseDate} 前交易日收盤與官方當沖統計 → 適用今日 ${targetDate} 盤中操作｜更新 ${updatedMdHm}`;
    } else {
      subEl.textContent = `資料基準：${baseDate || "--"} 最近收盤與官方當沖統計（前盤資料）→ 適用次一交易日 ${targetDate || "下個開盤日"} 盤中操作｜更新 ${updatedMdHm}`;
    }
  }

  const closeHead = $("daytradeCloseHead");
  if (closeHead) {
    closeHead.textContent = isTodayTarget ? `前收 (${baseMd})` : `基準收盤 (${baseMd})`;
    closeHead.title = `資料基準日 ${baseDate || "--"} 收盤價與當日漲跌幅`;
  }

  const trigHead = $("daytradeTriggerHead");
  if (trigHead) {
    trigHead.textContent = `${sessionPrefix}盤中操作建議與觸發價`;
  }

  const tab = state.activeDaytradeTab || "top_picks";
  const rows = data[tab] || [];
  const tbody = $("daytradeTableBody");
  if (!tbody) return;

  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="9" class="empty-state">此當沖策略目前無符合條件之上市櫃標的</td></tr>`;
    return;
  }

  const dirPillHtml = (dirCode, label) => {
    if (dirCode === "LONG") return `<span class="dt-dir-pill dt-dir-long">▲ ${escapeHtml(label || "做多")}</span>`;
    if (dirCode === "SHORT") return `<span class="dt-dir-pill dt-dir-short">▼ ${escapeHtml(label || "做空")}</span>`;
    return `<span class="dt-dir-pill dt-dir-dual">⇅ ${escapeHtml(label || "條件雙向")}</span>`;
  };

  tbody.innerHTML = rows
    .map((r) => {
      const watched = state.watchlistCodes.has(r.code);
      const otcTag = r.market === "TPEX" ? `<span class="mkt-pill-otc" title="上櫃 (TPEx)">櫃</span>` : "";
      const noShortTag = !r.can_short_dt ? `<span class="mkt-pill-noshort" title="暫停先賣後買，僅限先買後賣">禁空</span>` : "";

      let dirHtml = "";
      let stratTitle = "";
      let stratPerf = "";
      let stratTip = r.strategy_backtest_detail || "";
      let triggerHtml = "";
      let riskHtml = "";

      if (tab === "gap_fail_short") {
        dirHtml = dirPillHtml("SHORT", "做空");
        const isSE = !r.is_gap_fail_short && r.is_overext_short;
        stratTitle = isSE ? "S_E 高乖離轉弱空" : (r.is_overheated_fade ? "🔥 S_B 隔日沖過熱空" : "S_B 開高轉弱空");
        stratPerf = isSE ? "3Y +65.6%｜Shp 1.58" : "3Y +100.7%｜勝率52.4%";
        stratTip = isSE
          ? "3年60分K(1,165筆)含稅費+65.6%、MDD -9.4%、滑價壓測+26.9%"
          : "3年60分K(1,372筆)含稅費+100.7%、MDD -9.4%、Sharpe 1.88；60日5分K+20.8%";
        triggerHtml = `<div>開高 ≥ <strong class="mono">${fmtNum(r.gap_up_trigger, 2)}</strong> (+1.5%) 確認翻黑空</div><div class="section-sub" style="font-size:11.5px;margin-top:2px;">絕不開盤盲空；等 09:15–10:30 跌破開盤價／VWAP 進場</div>`;
        riskHtml = `<div class="mono">+2.0% / -5.0%</div><div class="section-sub" style="font-size:11px;">13:20 平倉</div>`;
      } else if (tab === "oversold_panic_long") {
        dirHtml = dirPillHtml("LONG", "做多");
        const isL3 = Boolean(r.is_oversold_panic_long);
        stratTitle = isL3 ? "L_3 超賣急殺反彈多" : "L_B 急殺洗盤反彈多";
        stratPerf = isL3 ? "3Y +34.4%｜PF 1.32" : "3Y +21.3%｜PF 1.17";
        stratTip = isL3
          ? "3年60分K(377筆)含稅費+34.4%、滑價壓測+23.3%、2024-2026全正"
          : "3年60分K(443筆)含稅費+21.3%、滑價壓測+9.6%、2024-2026全正";
        const pxTrig = isL3 ? r.panic_dn_trigger : (r.washout_dn_trigger || r.panic_dn_trigger);
        const pctTag = isL3 ? "-3.0%" : "-1.5%";
        triggerHtml = `<div>恐慌開低 ≤ <strong class="mono">${fmtNum(pxTrig, 2)}</strong> (${pctTag}) 承接做多</div><div class="section-sub" style="font-size:11.5px;margin-top:2px;">${isL3 ? `近5日累跌 ${fmtSigned(r.ret_5d, 1, "%")}，急殺宣洩搶短線反彈` : `基準收盤重挫 ${fmtSigned(r.change_pct, 1, "%")}，開盤再殺洗盤承接反彈`}</div>`;
        riskHtml = `<div class="mono">-2.5% / +6.0%</div><div class="section-sub" style="font-size:11px;">13:20 平倉</div>`;
      } else if (tab === "weak_orb_short") {
        dirHtml = dirPillHtml("SHORT", "做空");
        stratTitle = "5m 破線15分破低空";
        stratPerf = "60D 5m +11.1%｜勝率59.2%";
        stratTip = "60日5分K(152筆)含稅費+11.1%、勝率59.2%、PF 1.47、Sharpe 2.95";
        triggerHtml = `<div>跌破 09:15 前低且低於開盤價順勢空</div><div class="section-sub" style="font-size:11.5px;margin-top:2px;">空頭破 MA5/MA20；開盤不追大跌 (&gt;-4.5%)</div>`;
        riskHtml = `<div class="mono">+2.0% / 移停1.8%</div><div class="section-sub" style="font-size:11px;">13:20 平倉</div>`;
      } else {
        // Default tab: top_picks (綜合推薦 多+空) — uses each stock's exact primary verified strategy & direction
        dirHtml = dirPillHtml(r.direction, r.direction_label);
        stratTitle = `${r.is_overheated_fade ? "🔥 " : ""}${r.primary_strategy || ""} ${r.strategy_name || ""}`.trim();
        stratPerf = r.strategy_backtest || "";
        triggerHtml = `<div>${escapeHtml(r.playbook || "")}</div><div class="section-sub" style="font-size:11.5px;margin-top:2px;">${escapeHtml(r.playbook_sub || "")}</div>`;
        riskHtml = `<div class="mono">${escapeHtml(r.risk_text || "13:20 平倉")}</div><div class="section-sub" style="font-size:11px;">13:20 平倉</div>`;
      }

      const tickCls = r.tick_pct <= 0.16 ? "up" : (r.tick_pct > 0.30 ? "down" : "flat");

      return `
        <tr>
          <td>
            <div class="stock-cell">
              <span class="stock-code">${escapeHtml(r.code)}</span>
              <span class="stock-name">${escapeHtml(r.name)}</span>
              ${otcTag}${noShortTag}
            </div>
          </td>
          <td>${dirHtml}</td>
          <td class="num">
            <div class="mono" style="font-weight:700;">${fmtNum(r.price, 2)}</div>
            <div class="section-sub ${clsSign(r.change_pct)}" style="font-size:11.5px;">${fmtSigned(r.change_pct, 2, "%")}</div>
          </td>
          <td class="num">
            <div class="mono" style="font-weight:600;">${fmtNum(r.avg_val_5d_yi, 1)}億 <span class="section-sub">(${fmtNum(r.vol_ratio, 1)}x)</span></div>
            <div class="section-sub" style="font-size:11.5px;">振幅 ${fmtNum(r.avg_amp_5d, 1)}% · 沖 ${fmtNum(r.dt_ratio_pct, 0)}%</div>
          </td>
          <td class="num" title="升降單位 ${r.tick_size} 元 / 股價 ${r.price} 元｜${escapeHtml(r.trend_label || "")}">
            <div class="mono ${clsSign(r.ret_5d)}" style="font-weight:600;">${fmtSigned(r.ret_5d, 1, "%")}</div>
            <div class="section-sub ${tickCls}" style="font-size:11.5px;">跳動 ${fmtNum(r.tick_pct, 2)}%</div>
          </td>
          <td class="dt-strat-cell" title="${escapeHtml(stratTip)}">
            <div style="font-weight:700;font-size:12.5px;">${escapeHtml(stratTitle)}</div>
            <div class="section-sub" style="font-size:11px;margin-top:2px;">${escapeHtml(stratPerf)}</div>
          </td>
          <td class="dt-trigger-cell">${triggerHtml}</td>
          <td class="num" title="嚴格紀律：13:20 前強制平倉不留倉">${riskHtml}</td>
          <td class="num local-only">
            <button class="btn btn-sm ${watched ? "btn-ghost" : ""}" data-quick-add="${escapeHtml(r.code)}" data-quick-name="${escapeHtml(r.name)}" ${watched ? "disabled" : ""}>
              ${watched ? "已追蹤" : "+ 追蹤"}
            </button>
          </td>
        </tr>`;
    })
    .join("");
}

async function loadDaytradeScreen(refresh = false) {
  try {
    const url = window.STATIC_MODE ? "./data/tw_daytrade.json" : `/api/daytrade-screen?refresh=${refresh ? "true" : "false"}`;
    const res = await fetch(url, { cache: "no-cache" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    state.daytradeScreen = await res.json();
    renderDaytradeScreen();
  } catch (err) {
    if ($("daytradeMetaSub")) {
      $("daytradeMetaSub").textContent = `當沖標的載入失敗：${err.message}`;
    }
  }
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

  // Restore active tab from URL hash (#value, #themes, #daytrade, #chips, #news, #overview)
  const initialHash = window.location.hash.replace(/^#/, "");
  if (VALID_VIEWS.includes(initialHash)) {
    switchPrimaryView(initialHash, { updateHash: false, scrollTop: false });
  }

  bindEvents();
  $("valueTabs")?.addEventListener("click", (e) => {
    const btn = e.target.closest(".tab-btn");
    if (!btn) return;
    $("valueTabs").querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    state.activeValueTab = btn.dataset.tab;
    renderValueScreenTable();
  });
  $("themeLeaderTabs")?.addEventListener("click", (e) => {
    const btn = e.target.closest(".tab-btn");
    if (!btn) return;
    $("themeLeaderTabs").querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    state.activeThemeLeaderTab = btn.dataset.tab;
    renderThemeScreen();
  });
  $("daytradeTabs")?.addEventListener("click", (e) => {
    const btn = e.target.closest(".tab-btn");
    if (!btn) return;
    $("daytradeTabs").querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    state.activeDaytradeTab = btn.dataset.tab;
    renderDaytradeScreen();
  });
  $("chipScreenTabs")?.addEventListener("click", (e) => {
    const btn = e.target.closest(".tab-btn");
    if (!btn) return;
    $("chipScreenTabs").querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    state.activeChipScreenTab = btn.dataset.tab;
    renderChipScreen();
  });
  loadBriefing({ mode: "auto", refresh: false });
  loadValueScreen(false);
  loadThemeScreen(false);
  loadDaytradeScreen(false);
  loadChipScreen(false);
});
