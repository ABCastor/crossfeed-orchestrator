// Draws the panel: Tiles (B+), made human. Adapted from the round-11 designer's renderer for the
// live glance document, with the round's four deltas: the Resets tile names itself and says "Use",
// the surplus run is the deficit's shape in green, links live in their own tile, and the plan label
// is the plan's own name. Every movable section is a .blk[data-block]; drag.js lays them out from an
// order (a legal state).
(function () {
  // The view model is built from the live document after this file loads, and again on every
  // reload; read it through the window so a fresh document reaches every drawing function.
  const VM = new Proxy({}, { get: (_, key) => window.VM && window.VM[key], has: (_, key) => !!window.VM && key in window.VM });
  const L = window.LOGOS;
  const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const TICKET = "🎟\uFE0F", COIN = "🪙";
  const ICON = {
    refresh: '<svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M13.2 8.6A5.2 5.2 0 1 1 11.6 4"/><path d="M12.2 1.8v2.8H9.4"/></svg>',
    sliders: '<svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M2 4h12M2 8h12M2 12h12"/><circle cx="10.5" cy="4" r="1.6" fill="var(--bg)"/><circle cx="5" cy="8" r="1.6" fill="var(--bg)"/><circle cx="9" cy="12" r="1.6" fill="var(--bg)"/></svg>',
    ext: '<svg viewBox="0 0 12 12" width="9" height="9" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 8.5l5-5M4.5 3.5h4v4"/></svg>',
    updown: '<svg viewBox="0 0 10 12" width="8" height="10" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M2.5 4.5L5 2l2.5 2.5M2.5 7.5L5 10l2.5-2.5"/></svg>',
    grid: '<svg viewBox="0 0 18 18" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.5"><rect x="2.5" y="2.5" width="5.5" height="5.5" rx="1.4"/><rect x="10" y="2.5" width="5.5" height="5.5" rx="1.4"/><rect x="2.5" y="10" width="5.5" height="5.5" rx="1.4"/><rect x="10" y="10" width="5.5" height="5.5" rx="1.4"/></svg>',
    dots: '<svg viewBox="0 0 18 18" width="17" height="17" fill="currentColor"><circle cx="4" cy="9" r="1.6"/><circle cx="9" cy="9" r="1.6"/><circle cx="14" cy="9" r="1.6"/></svg>',
    plus: '<svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M8 3v10M3 8h10"/></svg>',
    info: '<svg viewBox="0 0 12 12" width="12" height="12" fill="none" stroke="currentColor" stroke-linecap="round" aria-hidden="true"><circle cx="6" cy="6" r="5"/><path d="M6 5.5v3M6 3.5v.1"/></svg>',
    grip: '<svg viewBox="0 0 6 10" width="6" height="10" fill="currentColor"><circle cx="1" cy="1" r="1"/><circle cx="5" cy="1" r="1"/><circle cx="1" cy="5" r="1"/><circle cx="5" cy="5" r="1"/><circle cx="1" cy="9" r="1"/><circle cx="5" cy="9" r="1"/></svg>',
  };
  // The Castor theme toggle (theme-toggle.html): one drawing per choice; the icon shows the choice, never the resolution.
  const THEME_ICON = {
    system: '<circle cx="12" cy="12" r="9"/><path class="t-half" d="M12 3a9 9 0 0 0 0 18Z" fill="currentColor" stroke="none"/>',
    light: '<circle cx="12" cy="12" r="5.25"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.28 5.28l1.41 1.41M17.31 17.31l1.41 1.41M18.72 5.28l-1.41 1.41M6.69 17.31l-1.41 1.41"/>',
    dark: '<path d="M20.6 14.65A9 9 0 0 1 9.35 3.4 9 9 0 1 0 20.6 14.65Z"/><path class="t-asterisk" transform="translate(15.4 1.4) scale(.3)" d="M11.6743 21.5000Q10.5596 21.5000 10.2049 20.7400Q9.8503 19.9800 10.0529 19.0173L11.1676 13.2920L7.0636 16.8387Q6.4049 17.4973 5.3663 17.6747Q4.3276 17.8520 3.7196 16.7373Q3.0609 15.6227 3.5929 14.9387Q4.1249 14.2547 4.9356 14.0013L10.4583 11.9747L5.4423 10.1507Q4.2263 9.7453 3.7449 8.9600Q3.2636 8.1747 3.8716 7.0600Q4.3783 6.0973 5.2649 6.1733Q6.1516 6.2493 6.8103 6.8067L11.2183 10.7080L10.2556 5.4387Q10.0529 4.2733 10.5343 3.3867Q11.0156 2.5000 12.2823 2.5000Q13.2956 2.5000 13.7009 3.1840Q14.1063 3.8680 13.8529 4.9320L12.6876 10.7587L16.8423 7.2120Q17.7036 6.5027 18.7169 6.4267Q19.7303 6.3507 20.3383 7.4653Q20.8956 8.4280 20.4396 9.0613Q19.9836 9.6947 18.9703 10.0493L13.3969 12.0253L18.4636 13.9507Q19.4769 14.3053 20.0343 15.1667Q20.5916 16.0280 19.9836 17.1427Q19.4769 18.1053 18.6409 18.0040Q17.8049 17.9027 17.0956 17.2440L12.6876 13.3427L13.6503 18.5613Q13.8529 19.5747 13.4223 20.5373Q12.9916 21.5000 11.6743 21.5000Z" fill="currentColor" stroke="none" />',
  };
  const THEME_NEXT = { system: "light", light: "dark", dark: "system" };
  let APPEARANCE = "system";
  // Crossfeed Chat's own mark is a colour logo with a light and a dark drawing; the panel's theme picks one.
  let THEME = "light";
  const themed = (name) => (name === "chat" && THEME === "dark" ? "chat-dark" : name);
  window.logoMarkup = (name) => (name && L[themed(name)]) || "";
  const logo = (name, size) => name && L[name] ? `<span class="logo" style="width:${size}px;height:${size}px">${L[themed(name)]}</span>` : "";
  const NAMES = { limits: "Limits", resets: "Resets", credits: "Credits", tokens: "Tokens", policy: "Spend policy",
    links: "Links", alert: "Alert", providers: "Providers", subscriptions: "Subscriptions", renewals: "Subscription renewals", other: "Other",
    status: "Status", spend: "Spend", balance: "Balance", models: "Models", activity: "Activity", morelist: "More", "metered-api": "Metered API today", "chat-starts": "Chats started" };
  const ADD_PROVIDER_HREF = "/#provider-setup";
  // Everything clickable carries its address and is a link to the keyboard: one delegated handler (panel.js) follows it.
  const hit = (href) => `data-href="${esc(href)}" role="link" tabindex="0"`;
  const sectionHref = (t) => t.pool === "antigravity-gemini" || (t.pools || []).some((p) => p.startsWith("antigravity")) ? "/#provider-antigravity" : "/#pool-" + encodeURIComponent(t.pool);
  const usageHref = (t) => "/usage#" + encodeURIComponent(t.pool);
  const tileName = (id) => id.startsWith("provider:") ? VM.tabTitle(id.slice(9)) : id === "upcoming" ? "Upcoming resets" : NAMES[id] || (VM.pluginTiles[id] ? VM.pluginTiles[id].title : id);

  // ---------- atoms ----------
  // Pace bar. Used mode: the fill grows from the left with what is used; past the pace tick it turns hatched
  // terracotta (deficit); short of the tick, a striped green run reaches the tick (surplus).
  // Left mode: the fill is what is left; the tick is the share that should still be left. Terracotta still
  // means deficit, olive-green still means surplus, and the words say it too.
  let MODE = "used";
  window.setMode = (m) => { MODE = m; };
  function bar(r, h, description) {
    const u = Math.max(0, Math.min(100, r.used));
    const v = MODE === "left" ? 100 - u : u, t = r.tick == null ? null : MODE === "left" ? 100 - r.tick : r.tick;
    let segs = "";
    const fillSplit = (end) => {
      if (MODE !== "used" || !(r.otherUsed >= 1) || end <= 0) {
        return `<b class="seg-fill${r.hot && r.count != null ? " seg-warning" : ""}" style="left:0;width:${end}%"></b>`;
      }
      const locEnd = Math.max(0, Math.min(end, u - r.otherUsed));
      const othW = Math.max(0, end - locEnd);
      return (locEnd > 0 ? `<b class="seg-fill" style="left:0;width:${locEnd}%"></b>` : "")
        + (othW > 0 ? `<b class="seg-other" style="left:${locEnd}%;width:${othW}%"></b>` : "");
    };
    if (r.full) segs = MODE === "left" ? "" : `<b class="seg-deficit" style="left:0;width:100%"></b>`;
    else if (t == null) segs = fillSplit(v);
    else if (r.delta > 0) segs = MODE === "left"
      ? `<b class="seg-fill" style="left:0;width:${v}%"></b><b class="seg-deficit" style="left:${v}%;width:${t - v}%"></b>`
      : `${fillSplit(t)}<b class="seg-deficit" style="left:${t}%;width:${v - t}%"></b>`;
    else segs = MODE === "left"
      ? `<b class="seg-fill" style="left:0;width:${t}%"></b><b class="seg-spare" style="left:${t}%;width:${v - t}%"></b>`
      : `${fillSplit(v)}<b class="seg-spare" style="left:${v}%;width:${t - v}%"></b>`;
    const tick = t == null ? "" : `<i class="tick" style="left:${t}%"></i>`;
    const label = description || `${fig(r)}${r.paceWord ? ", " + r.paceWord : ""}`;
    return `<span class="bar" style="height:${h}px" role="img" aria-label="${esc(label)}"><span class="clip">${segs}</span>${tick}</span>`;
  }
  const fig = (r) => r.full ? (r.fullText || "Used up")
    : MODE === "left" ? (r.figLeft || `${Math.round(100 - r.used)}% left`) : (r.figText || `${Math.round(r.used)}% used`);
  const paceWord = (r) => !r.paceWord ? "" : `<span class="pace ${r.state}">${r.state === "deficit" ? '<i class="up"></i>' : '<i class="dn"></i>'}${esc(r.paceWord)}</span>`;
  const windowLabel = (r) => `<span class="win"><span class="wn">${esc(r.window)}</span> <span class="q">· ${esc(r.resets)}</span></span>`;

  // The one limit row part. Figure where the eye lands, the window named top right, then the bar, then pace.
  function limitRow(r, href) {
    const heldTag = r.held ? `<span class="pace held"><span class="em">${TICKET}</span> ${r.held} held</span>` : "";
    const l3 = (r.paceWord || r.runsOut || heldTag) && !(r.full && !heldTag) ? `<div class="line l3">${r.full ? "" : paceWord(r)}${r.runsOut ? `<span class="pace deficit">${esc(r.runsOut)}</span>` : ""}${heldTag}</div>` : "";
    const splitNote = r.splitLine ? `<div class="split-note"><i class="split-dot" aria-hidden="true"></i><span>${esc(r.splitLine)}</span></div>` : "";
    return `<div class="lrow${href ? " hit" : ""}" ${href ? hit(href) : ""}><div class="line l1"><span class="fig num ${r.hot ? "hot" : ""}">${fig(r)}</span>${windowLabel(r)}</div>
      ${bar(r, 6)}${l3}${splitNote}</div>`;
  }
  function spark(days, w, h, what) {
    const n = days.length || 1, gap = 1.5, bw = Math.max(1, (w - gap * (n - 1)) / n), max = Math.max(...days, 1);
    const bars = days.map((v, i) => {
      const bh = v > 0 ? Math.max(2, Math.round((v / max) * h * 10) / 10) : 1;
      return `<rect x="${(i * (bw + gap)).toFixed(2)}" y="${(h - bh).toFixed(2)}" width="${bw.toFixed(2)}" height="${bh}" rx="${Math.min(1, bw / 2)}" class="${i === n - 1 ? "today" : v > 0 ? "day" : "zero"}"/>`;
    }).join("");
    return `<svg class="spark" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" role="img" aria-label="${esc(what || "Tokens")} per day, last ${n} days">${bars}</svg>`;
  }
  const grip = (id) => `<button class="grip" type="button" tabindex="0" aria-label="Move ${esc(tileName(id))}. Arrow keys move it." data-grip="${esc(id)}">${ICON.grip}</button>`;
  const btn = (txt, cls, act, key) => `<button type="button" class="btn ${cls || ""}" data-act="${act}" data-key="${esc(key || "")}">${esc(txt)}</button>`;

  // ---------- blocks ----------
  // Delta 1: the tile is titled "Resets", the row carries 🎟️ name · Next · until <date> · "Use".
  function resetsBlock(t, o) {
    const rows = t.resets.map((x) => {
      if (o.confirm === x.key) {
        const [ask, rest] = String(x.ask).split("? ");
        return `<div class="confirm" role="group" aria-label="${esc(x.ask)}">
          <div class="ask">${esc(ask)}?<br><span class="q">${esc(rest || "")}</span></div>
          ${x.effect ? `<div class="eff num">${esc(x.effect)}</div>` : ""}
          <div class="acts">${btn("Cancel", "", "cancel", x.key)}${btn("Use", "primary", "use", x.key)}</div></div>`;
      }
      if (o.used === x.key) return `<div class="rrow done"><span class="em">${TICKET}</span><span class="rn">${esc(x.name)}</span><span class="sp"></span><span class="q">Used. Reading again shortly.</span></div>`;
      return `<div class="rrow"><span class="em">${TICKET}</span><span class="rn">${esc(x.name)}</span>${x.next ? `<span class="next" title="Claude Code uses this one next">Next</span>` : ""}<span class="sp"></span><span class="q num until">until ${esc(x.until)}</span>${btn("Use", "sm", "ask", x.key)}</div>`;
    }).join("");
    if (o.confirmError) return `<div class="resets"><div class="rhead">Resets</div>${rows}<div class="eff num">${esc(o.confirmError)}</div></div>`;
    return `<div class="resets"><div class="rhead">Resets</div>${rows}</div>`;
  }
  function limitsBlock(t) {
    const href = sectionHref(t);
    return t.sections.map((s) => `<section class="lsec">${s.title ? `<div class="sech">${esc(s.title)}${!s.rows.length && s.note ? ` <span class="q">· ${esc(s.note)}</span>` : ""}</div>` : ""}${s.rows.map((r) => limitRow(r, href)).join("")}</section>`).join("");
  }
  // ---- Status: one provider's incident, or a calm line; Overview lists every current incident ----
  const incidentLine = (i) => `<div class="incident ${i.severe ? "severe" : ""}"><i></i><span><b>${esc(i.level)}</b> · ${esc(i.text)}</span></div>`;
  function statusBlock(t) {
    const body = t.incident ? incidentLine(t.incident) : `<div class="calm"><i></i><span>No incident reported</span></div>`;
    return `<div class="thead">Status</div><div class="statline${t.status_url ? " hit" : ""}" ${t.status_url ? hit(t.status_url) : ""}>${body}${t.status_url ? `<span class="go">${ICON.ext}</span>` : ""}</div>`;
  }
  function overviewStatusBlock() {
    if (!VM.incidents.length) return `<div class="thead">Status</div><div class="calm"><i></i><span>No incidents</span></div>`;
    return `<div class="thead">Status</div>` + VM.incidents.map((i) => `<div class="statline${i.url ? " hit" : ""}" ${i.url ? hit(i.url) : ""}><div class="incident ${i.severe ? "severe" : ""}"><i></i><span>${logo(i.logo, 14)} <b>${esc(i.title)}</b> · ${esc(i.level)}<br><span class="q">${esc(i.text)}</span></span></div></div>`).join("");
  }
  // ---- API pools: spend against the operator's budget, balance, models ----
  function spendBlock(t) {
    const a = t.api;
    const figs = a.spend || a.estimated ? `<div class="figs${a.estimated ? " metered-figs" : ""}">${["Today", "Week", "Month"].map(label => `<span><span class="q">${label}</span> <b class="num">${esc(a.spend?.[label.toLowerCase()] || "–")}</b></span>`).join("")}</div>` : "";
    const budgetLine = a.budget ? "" : `<div class="q note1">No monthly budget. <button type="button" class="lnkbtn" data-act="budget" data-key="${esc(t.id)}">Set one</button></div>`;
    const notes = [a.estimated && a.activity, a.source, a.freshness].filter(Boolean).map(s => `<div class="q note1">${esc(s)}</div>`).join("");
    const keys = a.keys.length ? `<div class="thead note1">API keys</div>` + a.keys.map(k => {
      const details = [k.week && `Week ${k.week}`, k.month && `Month ${k.month}`, k.activity].filter(Boolean);
      return `<div class="kv"><span>${esc(k.name)} ${k.id === "unattributed" ? "" : `<small class="q">${esc(k.id)}</small>`}</span><b class="num">${esc(k.today || "–")}</b></div>${details.length ? `<div class="q note1">${esc(details.join(" · "))}</div>` : ""}`;
    }).join("") : "";
    const error = a.error ? `<div class="q note1 bad">${esc(a.error)}</div>` : "";
    return `<div class="thead">Spend</div>${figs}${notes}${a.bar && a.bar.key === "spend" ? limitRow(a.bar, usageHref(t)) : ""}${budgetLine}${keys}${error}`;
  }
  function balanceBlock(t) {
    const b = t.api.balance, href = t.api.billingUrl;
    const kv = (label, value) => value ? `<div class="kv"><span class="q">${label}</span><span class="num">${esc(value)}</span></div>` : "";
    const bar = t.api.bar && t.api.bar.key !== "spend" ? limitRow(t.api.bar) : "";
    return `<div class="${href ? "hit" : ""}" ${href ? hit(href) : ""}><div class="thead">Balance</div>${bar}${kv("Credit", b.credits)}${kv("Left", b.left)}${kv("Key limit", b.limit)}${kv("Key left", b.remaining)}</div>`;
  }
  function modelsBlock(t) {
    const models = t.api && t.api.models.length ? t.api.models : t.modelRows || [];
    const rows = models.map((m) => {
      const id = m.full || m.model;
      const stats = m.full ? `<span class="num">${esc(m.text || (m.requests || 0).toLocaleString("en-US") + " runs")}</span>` : "";
      const name = `<span class="mn">${esc(m.name)}</span>${stats}`;
      return id ? `<button type="button" class="kv model-copy" data-copy-model="${esc(id)}" aria-label="Copy ${esc(id)}">${name}<span class="copy-label">Copy</span></button>` : `<div class="kv">${name}</div>`;
    }).join("");
    return `<div class="thead">Models</div>${rows}`;
  }
  function creditsBlock(t) {
    const c = t.credits;
    return `<div class="credits rrow"><span class="em">${COIN}</span><span class="rn num">${esc(c.amount)} credits</span><span class="sp"></span><span class="q num until">until ${esc(c.until)}</span></div>`;
  }
  // Delta 3: the tokens tile keeps only its number and sparkline; the links have their own tile.
  // The graph is the operator's to shape: a metric (tokens, cost, requests: what the pool has) and a range of days,
  // chosen from the tile's menu or Settings. Clicking it opens the usage page for the pool.
  function sparkTile(series, tabId, tileId, href, empty) {
    const sp = VM.sparkFor(series, tabId, tileId);
    if (!sp) return `<div class="q">${esc(empty || "No usage log on this machine yet.")}</div>`;
    const values = sp.values, n = values.length;
    if (!n) return '<div class="q">No daily readings yet.</div>';
    const max = Math.max(...values, sp.metric === "cost" ? 0.01 : 1);
    const unit = 10 ** (Math.floor(Math.log10(max)) - 1);
    const top = Math.ceil(max / unit) * unit;
    const topLabel = sp.metric === "cost" ? VM.dollars(top) : new Intl.NumberFormat("en", { notation: "compact", maximumSignificantDigits: 2 }).format(top);
    const bars = values.map((value, i) => {
      const dateKey = sp.day || VM.usageDay;
      const day = dateKey ? new Date(dateKey + "T12:00:00Z") : new Date(VM.now);
      day.setUTCDate(day.getUTCDate() - (n - 1 - i));
      const date = day.toLocaleDateString("en-GB", { timeZone: "UTC", day: "numeric", month: "short" });
      const valueText = sp.metric === "cost" ? VM.dollars(value) : value.toLocaleString("en-US") + " " + (sp.chats ? value === 1 ? "chat" : "chats" : sp.metric);
      const label = date + " · " + valueText;
      const h = Math.min(100, 100 * value / top);
      const mark = i === n - 1 && !h ? '<line class="today-zero" x1="' + (i*10+1.4) + '" x2="' + (i*10+8.6) + '" y1="99" y2="99"/>' : "";
      return `<g data-point="${i}" data-label="${esc(label)}"><rect class="point-zone" x="${i*10}" y="0" width="10" height="100"/><rect class="${i === n-1 ? "today" : "day"}" x="${i*10+1.4}" y="${100-h}" width="7.2" height="${h}"/>${mark}</g>`;
    }).join("");
    const head = sp.chats ? `<b>${esc(sp.label)}</b>` : `<a class="tok" href="${esc(href)}" data-href="${esc(href)}"><b class="num">${esc(sp.figure)}</b> <span class="q">${esc(sp.word)}</span></a>
      <button type="button" class="tmore" data-act="sparkmenu" data-key="${esc(tabId + "/" + tileId)}" aria-label="Graph options">${ICON.dots}</button>`;
    return `<div class="tokline chart-tile" data-spark="${esc(tabId + "/" + tileId)}">
      <div class="chart-head">${head}</div>
      <div class="chart-range">Last ${n} ${n === 1 ? "day" : "days"}<output class="point-label"></output></div>
      <div class="chart-plot"><span class="chart-scale"><span>${esc(topLabel)}</span><span>0</span></span>
      <svg class="spark" viewBox="0 0 ${10*n} 100" preserveAspectRatio="none" tabindex="0" role="slider" aria-label="${esc(sp.label)} per day" aria-valuemin="1" aria-valuemax="${n}" aria-valuenow="${n}">
      ${bars}</svg></div><div class="chart-end">Today</div></div>`;
  }
  window.sparkInfo = (tabId, tileId) => {
    const series = tabId === "overview" ? VM.allSeries : (VM.tabs[tabId] || {}).series;
    const chart = VM.sparkFor(series, tabId, tileId);
    return chart?.chats ? null : chart;
  };
  function linksBlock(links) {
    return `<div class="links${links.length < 2 ? " one" : ""}">` + links.map((link) =>
      `<a class="lnk" href="${esc(link.href)}">${esc(link.label)} ${ICON.ext}</a>`).join("") + `</div>`;
  }
  function policyBlock(p) {
    return `<div class="plabel q">Spend policy</div><button type="button" class="popup" aria-haspopup="menu" data-act="policy" data-subscription="${esc(p.id || "")}" data-level="${esc(p.raw || "")}"><span>${esc(p.level)}</span>${ICON.updown}</button>`;
  }
  function subsBlock() {
    if (!VM.subs.length) return `<div class="q">No subscription price set in the access overlay yet.</div>`;
    const rows = VM.subs.map((s) => `<div class="srow"><span class="sn">${esc(s.name)}${s.note ? ` <span class="q">${esc(s.note)}</span>` : ""}</span><span class="sh">${s.shareText || ""}</span><span class="sf q num">${esc(s.full)}</span><span class="sy num">${esc(s.yoursText)}</span></div>`).join("");
    return `<div class="subs">${rows}<div class="srow total"><span class="sn">You pay a month</span><span class="sh"></span><span class="sf"></span><span class="sy num">${esc(VM.total)}</span></div></div>`;
  }
  // BR-CHAT-USAGE-001
  const chatCount = n => Number(n).toLocaleString("en-US");
  function chatUsageBlock(t, overview) {
    const { today, week, pro } = t.chat;
    const title = overview ? `<a class="chat-title" href="#tab=${t.id}" data-goto="${t.id}">${logo(t.logo, 16)}<b>${esc(t.fullTitle)}</b></a>` : "";
    const count = pro ? `${chatCount(pro.count)} of ~${chatCount(pro.allowance)} this week` : "";
    const gauge = pro ? `<details class="chat-pro"><summary title="${esc(pro.note)}">
      <span class="chat-pro-line"><b>${esc(pro.title)}</b><span class="num${pro.hot ? " hot" : ""}">${esc(count)}</span></span>
      ${bar(pro, 5, `${pro.title}: ${count}, estimated allowance`)}<span class="chat-estimate q">Estimated allowance ${ICON.info}</span>
      </summary><p>${esc(pro.note)}</p></details>` : "";
    const unit = t.chatActivity ? (today === 1 ? "request" : "requests") : (today === 1 ? "chat" : "chats");
    return `<section class="chat-usage">${title}${gauge}<p class="chat-count q num">${chatCount(today)} ${unit} today · ${chatCount(week)} this week</p></section>`;
  }
  function upcomingResets() {
    if (!VM.upcoming.length) return "";
    return `<section class="upcoming"><h2>Upcoming resets</h2><ol>${VM.upcoming.map(r =>
      `<li><time datetime="${new Date(r.at).toISOString()}">${esc(r.clock)}</time><span>${logo(r.logo,16)}<strong>${esc(r.title)}</strong><span class="q">${esc(r.window)}</span></span></li>`
    ).join("")}</ol></section>`;
  }
  function renewalsBlock() {
    if (!VM.renewals?.length) return "";
    return `<section class="upcoming renewals"><div class="upcoming-head"><h2>Subscription renewals</h2><a class="lnk quietlnk" href="/settings#subscriptions" data-href="/settings#subscriptions">Edit</a></div><ol>${VM.renewals.map(r =>
      `<li${r.soon ? ' class="soon"' : ""}><time datetime="${esc(r.date)}">${esc(r.dateLabel)} · ${esc(r.inWords)}</time><span>${logo(r.logo, 16)}<strong>${esc(r.name)}</strong>${r.yoursText ? `<span class="q num rprice">${esc(r.yoursText)}</span>` : ""}</span></li>`
    ).join("")}</ol></section>`;
  }
  function overviewCard(id) {
    const o = VM.overview[id], r = o.row;
    const held = (r.held || o.resets) ? `<span class="held num" title="${r.held || o.resets} limit resets held"><span class="em">${TICKET}</span>${r.held || o.resets}${r.held ? " held" : ""}</span>` : "";
    const splitNote = r.splitLine ? `<div class="split-note"><i class="split-dot" aria-hidden="true"></i><span>${esc(r.splitLine)}</span></div>` : "";
    return `<a class="ocard" href="#" id="overview-${esc(id)}" data-goto="${esc(id)}"><div class="line l1"><span class="oname">${logo(o.logo, 16)}<span class="t">${esc(o.title)}</span>${held}</span><span class="fig num ${r.hot ? "hot" : ""}">${fig(r)}</span></div>
      ${bar(r, 5)}
      <div class="line l3"><span class="q owin"><span class="wn">${esc(r.window)}</span> · ${esc(r.resets)}</span>${r.full ? "" : paceWord(r)}</div>${splitNote}${o.warning ? `<div class="owarning">${esc(o.warning)}</div>` : ""}</a>`;
  }
  function alertBlock() {
    const v = VM.verdict;
    // A held reset is offered here: Use opens the reset's own confirmation on its provider's tab, never spends it.
    const use = v.use ? `<span class="sp"></span><button type="button" class="btn" data-act="askgo" data-key="${esc(v.use.key)}" data-tab="${esc(v.use.tab)}">Use</button>` : "";
    const notes = (VM.notices || []).map((n) => `<div class="line l3 notice q">${esc(n.text)}</div>`).join("");
    return `<div class="alertblk line l1"><span class="verdict ${v.tone}"><i></i>${esc(v.words)}</span>${use}</div>${notes}`;
  }
  function meteredTodayBlock() {
    return `<div class="thead">Metered API today</div>` + VM.meteredToday.map(r => {
      const href = VM.tabs[r.id] ? `#tab=${encodeURIComponent(r.id)}` : usageHref({ pool: r.id });
      const go = VM.tabs[r.id] ? `data-goto="${esc(r.id)}"` : "";
      return `<a class="ocard" href="${esc(href)}" ${go}><div class="line l1"><span class="oname">${logo(r.logo, 16)}${esc(r.title)}</span><b class="num">${esc(r.amount)}</b></div>
        <div class="q">${esc(r.tokens)}${r.tokens && r.warning ? " · " : ""}${r.warning ? `<span class="hot">${esc(r.warning)}</span>` : ""}</div></a>`;
    }).join("");
  }
  function providersBlock() {
    // Only the Shown tabs get a card: what is In More stays out of the first view (the alert line still speaks for it).
    const ids = VM.stripOrder.filter((id) => VM.overview[id]);
    if (!ids.length) return `<div class="q">${VM.moreIds.length ? "Your providers are in More." : "No provider has a limit to show yet."}</div>`;
    return `<div class="olist">${ids.map(overviewCard).join("")}</div>`;
  }
  // Add provider: the console's form, which opens on arrival (a quiet row, never an accent).
  const addProvider = (cls) => `<a class="addp ${cls}" href="${ADD_PROVIDER_HREF}" data-add-provider><span class="plus">${ICON.plus}</span><span>Add provider</span></a>`;
  // More: the tabs folded behind the strip's last tab. Each row opens its tab; a row dragged onto the strip moves it back.
  function moreBlock() {
    const rows = VM.moreIds.map((id) => {
      const t = VM.tabs[id], o = VM.overview[id], r = o && o.row;
      return `<button type="button" class="mrow" data-more-id="${esc(id)}" data-goto="${esc(id)}" title="Drag onto the tabs to show it there">${logo(t.logo, 17)}<span class="mn">${esc(t.title === "Chat" ? "Crossfeed Chat" : t.fullTitle || t.title)}</span><span class="sp"></span>${t.api?.moneyToday ? `<span class="fig num">${esc(t.api.moneyToday)}</span>` : r ? `<span class="fig num ${r.hot ? "hot" : ""}">${esc(fig(r))}</span>` : `<span class="q">No reading</span>`}</button>`;
    }).join("");
    const others = (VM.otherPools || []).map((o) => `<button type="button" class="mrow" data-goto="other"><span class="glyph">${ICON.dots}</span><span class="mn">${esc(o.name)}</span><span class="sp"></span><span class="q num">${esc(o.note || "Not metered")}</span></button>`).join("");
    const hint = !rows && !others ? `<div class="q mhint">Drag a tab here to tuck it away.</div>` : "";
    return `<div class="mlist">${rows}${others}${hint}${addProvider("mrow")}</div>`;
  }
  function otherBlock() {
    return `<div class="other"><div class="t">Not metered</div><div class="q">${esc(VM.other.join(" · ") || "Nothing outside a quota pool")}</div></div>`;
  }

  // A plugin's document, drawn with the same parts as a built-in tile: bar = the pace bar.
  function pluginBlock(key) {
    const entry = VM.pluginTiles[key];
    if (!entry) return `<div class="q">This plugin tile is not enabled or has no reading yet.</div>`;
    const doc = entry.doc || {};
    const rows = (doc.rows || []).map((row) => {
      if (row.kind === "bar") {
        const r = { used: row.used == null ? 0 : row.used, tick: row.pace == null ? null : row.pace, delta: row.pace == null ? null : (row.used || 0) - row.pace,
          full: row.used != null && row.used >= 100, window: row.window || "", resets: row.resets_at ? "resets " + row.resets_at.slice(0, 10) : "",
          paceWord: null, runsOut: null, hot: row.used != null && row.used >= 90 };
        return `<div class="prow"><div class="line l1"><span class="fig num">${row.used == null ? "no reading" : fig(r)}</span><span class="win"><span class="wn">${esc(r.window)}</span> <span class="q">${r.resets ? "· " + esc(r.resets) : ""}</span></span></div>${bar(r, 6)}</div>`;
      }
      if (row.kind === "value") return `<div class="prow pvrow"><span class="plabel">${esc(row.label)}</span><span class="pval num ${row.tone === "warn" ? "hot" : ""}">${esc(row.value)}</span></div>`;
      if (row.kind === "sparkline") return `<div class="prow"><div class="tokline"><span class="tok"><span class="q">${esc(row.label)}</span>${row.today ? ` <b class="num">${esc(row.today)}</b>` : ""}</span>${spark(row.values.map(Number), 52, 16)}</div></div>`;
      if (row.kind === "link") return `<div class="prow"><a class="lnk" href="${esc(row.url)}">${esc(row.label)} ${ICON.ext}</a></div>`;
      return `<div class="prow">${esc(row.text || "")}</div>`;
    }).join("");
    // A healthy tile says nothing about being healthy; only a warning or an error is worth a word.
    const status = doc.status && doc.status !== "ok"
      ? `<div class="pstatus ${doc.status === "error" ? "error" : ""}">${esc(doc.status)}</div>` : "";
    const first = (doc.rows || []).find((row) => row.kind === "link" && row.url);
    return `<div class="ptile${first ? " hit" : ""}" ${first ? hit(first.url) : ""}><div class="ptitle">${esc(doc.title || entry.title)}</div>${status}${rows}</div>`;
  }

  // Which tiles a tab has, in the operator's order (panel preferences), each only when it has something to say.
  function available(tabId, id) {
    if (id.startsWith("plugin:")) return !!VM.pluginTiles[id];
    if (tabId === "overview") {
      // Status shows itself while a provider has an incident, and always when the operator has added it to the tab.
      if (id === "upcoming") return !!VM.upcoming.length;
      if (id === "renewals") return !!(VM.renewals && VM.renewals.length);
      if (id === "metered-api") return !!VM.meteredToday.length;
      if (id === "provider:chatgpt-work" && VM.tabs["chatgpt-work"]?.chat) return true;
      if (id.startsWith("provider:")) return VM.stripOrder.includes(id.slice(9)) && !!VM.overview[id.slice(9)];
      if (id === "status") return VM.incidents.length > 0 || (VM.prefs.tiles?.[window.layoutKey(tabId)] || VM.prefs.tiles?.overview || []).includes("status");
      return ["alert", "providers", "subscriptions", "tokens", "links"].includes(id);
    }
    if (tabId === "other") return id === "other";
    if (tabId === "more") return id === "morelist";
    const t = VM.tabs[tabId];
    if (!t) return false;
    if (id === "chat-starts") return !!t.chatActivity;
    if (id === "limits") return !!t.chat || t.sections.some((s) => s.rows.length || s.note);
    if (id === "resets") return !!t.resets;
    if (id === "credits") return !!t.credits;
    if (id === "tokens") return !!(t.tokens || t.series);
    if (id === "policy") return !!t.policy;
    if (id === "links") return true;
    if (id === "status") return !!(t.incident || t.status_url);
    if (id === "spend") return !!(t.api && (t.api.estimated || t.api.keys.length || t.api.spend || t.api.bar?.key === "spend"));
    if (id === "balance") return !!(t.api && t.api.balance);
    if (id === "models") return !!(t.api?.models.length || t.modelRows?.length);
    if (id === "activity") return !!(t.series && VM.sparkFor(t.series, tabId, "activity"));
    return false;
  }
  // Crossfeed Chat is a subscription that reports no money, so it has no spend or balance tile.
  const RELAY = ["chatgpt-work"];
  window.defaultTiles = (tabId) => tabId === "overview" ? ["alert", "providers", "subscriptions", "tokens", "links"]
    : tabId === "other" ? ["other"]
    : tabId === "more" ? ["morelist"]
    : RELAY.includes(tabId) ? ["limits", "activity", "models", "status", "links"]
    : ["openrouter-free", "gemini-metered"].includes(tabId) || (VM.tabs[tabId] && VM.tabs[tabId].isApi)
      ? ["limits", "spend", "balance", "models", "activity", "status", "links"]
      : ["limits", "resets", "credits", "tokens", "policy", "status", "links"];
  // The tiles a tab lists: the operator's list, or the default; Overview adds Status before Links while an incident exists.
  // Until a web-only arrangement is saved, derive the dashboard from the shared panel order.
  window.layoutKey = tab => tab === "overview" && window.location?.pathname === "/overview" ? "web-overview" : tab;
  window.hiddenFor = tab => {
    const hidden = VM.prefs.hidden_tiles || {}, key = window.layoutKey(tab);
    return new Set([...(hidden[tab] || []), ...(key === tab ? [] : hidden[key] || [])]);
  };
  window.tileList = (tabId, defaults = false) => {
    const tiles = defaults ? {} : VM.prefs.tiles || {}, key = window.layoutKey(tabId);
    let listed = (tiles[tabId] || window.defaultTiles(tabId)).slice();
    if (tabId === "chatgpt-work" && VM.tabs[tabId]?.chatActivity && !listed.includes("chat-starts")) listed.unshift("chat-starts");
    if (key !== tabId) {
      const providers = VM.stripOrder.filter(id => VM.overview[id]).map(id => "provider:" + id);
      const showProviders = !(VM.prefs.hidden_tiles?.overview || []).includes("providers");
      listed = listed.flatMap(id => id === "providers" ? [...(showProviders ? providers : []), "upcoming"] : [id]);
      if (!listed.includes("upcoming")) listed.push("upcoming");
      const chat = "provider:chatgpt-work";
      if (VM.tabs["chatgpt-work"]?.chat && !listed.includes(chat)) listed.splice(listed.indexOf("upcoming"), 0, chat);
      if (tiles[key]) {
        listed = [...tiles[key], ...listed.filter(id => !tiles[key].includes(id))];
        listed = listed.filter(id => !id.startsWith("provider:") || id === chat || (showProviders && providers.includes(id)));
      }
    }
    if (tabId === "overview" && VM.renewals?.length && !listed.includes("renewals")) {
      const anchor = listed.indexOf("upcoming");
      const subAt = listed.indexOf("subscriptions");
      const at = anchor >= 0 ? anchor + 1 : subAt >= 0 ? subAt + 1 : listed.length;
      listed.splice(at, 0, "renewals");
    }
    if (tabId === "overview" && VM.meteredToday.length && !listed.includes("metered-api")) {
      listed.splice(listed.indexOf("alert") + 1, 0, "metered-api");
    }
    if (tabId === "overview" && VM.incidents.length && !listed.includes("status")) {
      const at = listed.indexOf("links");
      listed.splice(at < 0 ? listed.length : at, 0, "status");
    }
    return listed;
  };
  window.blocksFor = function (tabId, dir) {
    if (tabId === "other") return ["other"];
    if (tabId === "more") return ["morelist"];
    const listed = window.tileList(tabId);
    const off = window.hiddenFor(tabId);
    return listed.filter((id) => !off.has(id) && available(tabId, id));
  };
  // B+ pairs two small tiles side by side (design r11); drag.js lays a pair out together.
  window.isHalf = (dir, id) => dir === "B" && ["tokens", "policy", "credits", "balance", "activity"].includes(id);
  window.tileLabel = tileName;
  window.tileAvailable = available;

  function blockHTML(dir, tabId, id, o) {
    let inner = "";
    if (id.startsWith("plugin:")) {
      // A plugin tile can sit on any tab, Overview included: it is checked before the tab's own parts.
      inner = pluginBlock(id);
    } else if (tabId === "overview") {
      if (id === "alert") inner = alertBlock();
      else if (id === "providers") inner = providersBlock();
      else if (id === "metered-api") inner = meteredTodayBlock();
      else if (id === "upcoming") inner = upcomingResets();
      else if (id === "renewals") inner = renewalsBlock();
      else if (id === "provider:chatgpt-work" && VM.tabs["chatgpt-work"]?.chat) inner = chatUsageBlock(VM.tabs["chatgpt-work"], true);
      else if (id.startsWith("provider:")) inner = overviewCard(id.slice(9));
      else if (id === "subscriptions") inner = subsBlock();
      else if (id === "tokens") inner = sparkTile(VM.allSeries, "overview", "tokens", "/usage");
      else if (id === "status") inner = overviewStatusBlock();
      else if (id === "links") inner = linksBlock([{ label: "Usage and cost", href: "/usage" }]);
    } else if (tabId === "other") {
      inner = otherBlock();
    } else if (tabId === "more") {
      inner = moreBlock();
    } else {
      const t = VM.tabs[tabId];
      if (id === "chat-starts") {
        const counts = t.chatActivity;
        const stat = (name, row) => '<div class="srow"><strong class="sn">' + name + '</strong><span class="num">' +
          (Number.isInteger(row?.today) && Number.isInteger(row?.seven_days) ? esc(row.today + ' today · ' + row.seven_days + ' in 7 days') : 'Not measured') + '</span></div>';
        const since = counts.gpt?.since ? new Date(counts.gpt.since).toLocaleString(undefined, {month:'short', day:'numeric', hour:'2-digit', minute:'2-digit'}) : null;
        inner = '<b>Chats started</b>' + stat('GPT', counts.gpt) + stat('Gemini Studio', counts.gemini) + '<small class="q">' +
          (since ? 'GPT counted since ' + esc(since) + '. ' : '') + 'Gemini counts saved chats first used by Crossfeed. No limit.</small>';
      } else if (id === "limits") inner = t.chat ? chatUsageBlock(t, false) : limitsBlock(t);
      else if (id === "resets") inner = resetsBlock(t, o);
      else if (id === "credits") inner = creditsBlock(t);
      else if (id === "tokens") inner = sparkTile(t.series, tabId, "tokens", usageHref(t));
      else if (id === "activity") inner = sparkTile(t.series, tabId, "activity", usageHref(t));
      else if (id === "policy") inner = policyBlock(t.policy);
      else if (id === "status") inner = statusBlock(t);
      else if (id === "spend") inner = spendBlock(t);
      else if (id === "balance") inner = balanceBlock(t);
      else if (id === "models") inner = modelsBlock(t);
      else if (id === "links") {
        const links = [{ label: "Usage and cost", href: usageHref(t) }];
        if (t.status_url) links.push({ label: "Status", href: t.status_url });
        if (t.api && t.api.billingUrl) links.push({ label: "Billing", href: t.api.billingUrl });
        inner = linksBlock(links);
      }
    }
    const kind = tabId === "overview" && id === "providers" ? " prov" : "";
    return `<div class="blk${isHalf("B", id) ? " half" : ""}${kind}" data-block="${esc(id)}"><div class="lift">${id === "morelist" ? "" : grip(id)}<div class="inner">${inner}</div></div></div>`;
  }

  // ---------- frame ----------
  function tabsHTML(sel, order) {
    // The strip: Overview, the Shown tabs, then one More. More is the selected tab while its list or anything in it is open.
    const inMore = sel === "more" || sel === "other" || VM.moreIds.includes(sel);
    const all = [{ id: "overview", title: "Overview", icon: "grid" },
      ...order.filter((id) => VM.tabs[id]).map((id) => ({ id, title: VM.tabs[id].title, logo: VM.tabs[id].logo })),
      { id: "more", title: "More", icon: "dots" }];
    return `<nav class="tabs${all.length > 7 ? " dense" : ""}" role="tablist">` + all.map((t) => {
      const on = t.id === "more" ? inMore : t.id === sel;
      const r = t.id === "more" ? VM.moreRow : VM.tabs[t.id]?.chat?.pro || VM.overview[t.id]?.row;
      const mark = t.logo ? logo(t.logo, 17) : `<span class="glyph">${ICON[t.icon]}</span>`;
      const fixed = t.id === "overview" || t.id === "more";
      const value = r ? (MODE === "left" ? 100 - r.used : r.used) : 0;
      const tick = `<i class="qt">${value > 0 ? `<b class="${r.hot ? "hot" : ""}" style="width:${value}%"></b>` : ""}</i>`;
      return `<button type="button" role="tab" aria-selected="${on}" class="tab${on ? " on" : ""}${fixed ? " fixed" : ""}" data-tab-id="${esc(t.id)}"><span class="tlift">${mark}<span class="tl">${esc(t.title)}</span>${tick}</span></button>`;
    }).join("") + `</nav>`;
  }
  const themeBtn = () => {
    const now = THEME_ICON[APPEARANCE] ? APPEARANCE : "system", next = THEME_NEXT[now];
    return `<button type="button" class="ibtn theme" title="Theme: ${now}" data-act="theme" data-theme-toggle aria-pressed="${now === "dark"}" aria-label="Theme: ${now}. Switch to ${next}"><svg class="castor-tool-icon" viewBox="0 0 24 24" width="15" height="15" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">${THEME_ICON[now]}</svg></button>`;
  };
  const iconBtns = (tip) => `<span class="ibtns">${themeBtn()}<button type="button" class="ibtn" title="${esc(tip || "Refresh now")}" data-act="refresh" aria-label="Refresh now">${ICON.refresh}</button><button type="button" class="ibtn" title="Settings" data-act="settings" aria-label="Settings">${ICON.sliders}</button></span>`;
  function header(tabId, key) {
    if (tabId === "overview") {
      return `<header class="hd ov"><div class="line l1"><span class="name">Overview</span><span class="sp"></span>${iconBtns()}</div></header>`;
    }
    if (tabId === "more") return `<header class="hd"><div class="line l1"><span class="name">More</span><span class="sp"></span>${iconBtns()}</div></header>`;
    if (tabId === "other") return `<header class="hd"><div class="line l1"><span class="name">Other</span><span class="sp"></span>${iconBtns()}</div><div class="line sub"><span class="q">Not metered</span></div></header>`;
    const t = VM.tabs[key || tabId];
    if (!t) return `<header class="hd"><div class="line l1"><span class="name">${esc(tabId)}</span><span class="sp"></span>${iconBtns()}</div></header>`;
    const badge = t.badge ? `<span class="badge ${t.badge.tone}"><i></i>${esc(t.badge.word)}</span>` : "";
    const billing = t.planBilling ? `<div class="line sub billing"><a class="${t.planBilling.soon ? "hot" : "q"}" href="/settings#subscriptions" data-href="/settings#subscriptions">${esc(t.planBilling.text)}</a></div>` : "";
    return `<header class="hd"><div class="line l1">${logo(t.logo, 18)}<span class="name">${esc(t.fullTitle || t.title)}</span>${t.plan ? `<span class="plan">${esc(t.plan)}</span>` : ""}<span class="sp"></span>${badge}</div>
      <div class="line sub"><span class="q">${esc(t.updated)}</span><span class="sp"></span>${iconBtns()}</div>${billing}</header>`;
  }
  // o: { order: [block ids], tabOrder: [provider ids], confirm: resetKey, used: resetKey, mode }
  window.renderPanel = function (dir, tabId, theme, o = {}) {
    MODE = o.mode || "used";
    APPEARANCE = o.appearance || "system";
    THEME = theme === "dark" ? "dark" : "light";
    const tabOrder = o.tabOrder || VM.stripOrder;
    const order = o.order || blocksFor(tabId, dir);
    const alertHeader = o.dashboard && tabId === "overview" && order.includes("alert");
    const blocks = order.filter((id) => !alertHeader || id !== "alert").map((id) => blockHTML(dir, tabId, id, { ...o, tabOrder })).join("");
    // Plan tabs normally list limits, not a Models tile. Offer the runnable IDs
    // below those tiles without changing the order or unhiding an operator-hidden tile.
    const extraModels = VM.tabs[tabId] && available(tabId, "models") && !tileList(tabId).includes("models") &&
      !((VM.prefs.hidden_tiles || {})[tabId] || []).includes("models")
      ? `<details class="plan-models"><summary>Models</summary>${modelsBlock(VM.tabs[tabId])}</details>` : "";
    return `<div class="panel dir${dir} ${theme}" data-dir="${dir}" data-tab="${esc(tabId)}" data-theme="${theme}" data-mode="${MODE}">${tabsHTML(tabId, tabOrder)}<div class="body">${alertHeader ? `<header class="hd ov reading-head"><div class="summary">${alertBlock()}</div>${iconBtns()}</header>` : header(tabId, o.tabKey)}<div class="blocks" data-scope="${tabId === "overview" ? "overview" : "provider"}">${blocks}</div>${extraModels}${o.dashboard && tabId === "overview" ? '<button class="arrange" type="button" data-act="arrange">Arrange tiles</button>' : ""}${tabId === "overview" ? addProvider("addtile") : ""}</div><div class="live" aria-live="polite"></div></div>`;
  };
  window.blockHTML = blockHTML;
  window.ICONS = ICON;
})();
