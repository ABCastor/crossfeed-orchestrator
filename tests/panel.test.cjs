// The panel's view model and renderer, run headless: the four r11b deltas, the tile order the
// preferences file gives, plugin tiles, and the promise that nothing external is loaded.
"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const ROOT = path.resolve(__dirname, "..");
const PANEL = path.join(ROOT, "scripts", "console-assets", "panel");

function sandbox() {
  // In a browser `window` IS the global object, and the panel's scripts rely on that (one script
  // sets window.blocksFor, another calls it by name). Mirror that here rather than half-emulate it.
  const globals = { console, Intl, JSON };
  globals.window = globals;
  const context = vm.createContext(globals);
  for (const file of ["logos.js", "model.js", "render.js"]) {
    vm.runInContext(fs.readFileSync(path.join(PANEL, file), "utf8"), context, { filename: file });
  }
  return context;
}

function glance(overrides = {}) {
  const days = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14];
  return {
    schema: 1,
    title: "Claude 12% · Codex 40%",
    generated_at: "2026-11-27T10:00:00Z",
    pools: [
      { pool: "claude", label: "Claude", state: "healthy", used_percent: 50, subscription: "claude",
        plan: { name: "Claude Max 20x" }, status_url: "https://status.claude.com/",
        reading_age_s: 240, reading_observed_at: "2026-11-27T09:56:00Z",
        tokens: { today: 240000, days },
        limits: [
          { name: "weekly", title: "Weekly", minutes: 10080, used_percent: 50, active: true,
            resets: "Tue 1 Dec 14:00", reset_at: "2026-12-01T13:00:00Z",
            pace: { elapsed_percent: 39.7, status: "deficit", words: "10% in deficit, runs out in 2d 18h", runs_out_in_s: 240235 } },
          { name: "claude-weekly-scoped-fable", title: "Weekly", scope: "Fable only", minutes: 10080, used_percent: 16,
            active: true, resets: "Tue 1 Dec 14:00",
            pace: { elapsed_percent: 39.7, status: "surplus", words: "24% surplus" } },
        ],
        limit_resets: [
          { key: "weekly", label: "Weekly limit reset", left: 2, total: 2, clears: ["seven_day"],
            expires_at: "2026-12-10T00:00:00Z", usable_now: true, next: true },
        ] },
      { pool: "codex", label: "Codex (ChatGPT)", state: "healthy", used_percent: 71, subscription: "codex",
        plan: { name: "ChatGPT Pro" }, reading_age_s: 300,
        limits: [{ name: "weekly", title: "Weekly", minutes: 10080, used_percent: 71, active: true,
                   resets: "Thu 3 Dec 00:15", pace: { elapsed_percent: 23, status: "deficit", words: "48% in deficit" } }],
        credits: { balance: 2, expires_at: "2026-12-12T22:44:04Z" } },
      { pool: "github-copilot-student", label: "GitHub Copilot", state: "healthy", used_percent: 37,
        limits: [{ name: "monthly", title: "Monthly", minutes: 43200, used_percent: 37, active: true, resets: "Thu 10 Dec" }] },
      { pool: "gemini-metered", label: "Gemini API", plan: { name: "Gemini API key" } },
    ],
    subscriptions: [{ id: "claude", level: "normal", pools: ["claude"] }, { id: "codex", level: "forced", pools: ["codex"] }],
    subscription_spend: {
      plans: [{ id: "claude", name: "Claude Max 20x", amount: "183.00", currency: "GBP", period: "month", share: null, operator_amount: "183.00" },
              { id: "codex", name: "ChatGPT Pro", amount: "200", currency: "USD", period: "month", share: "1/2", operator_amount: "100.00" }],
      monthly: [], unpriced: 0, unsplit: 1, unavailable: false,
      usd: { total: "432.33", operator: "332.33", rates_as_of: "2026-11-27", approximate: true },
    },
    plugins: [{ plugin: "hello-tile", tile: "hello-tile/bar", tab: "claude", observed_at: "2026-11-27T10:00:00Z", error: null,
                doc: { title: "A pace bar", status: "warn", rows: [
                  { kind: "bar", label: "Minutes", used: 58, pace: 41, window: "Monthly", resets_at: "2026-12-01T00:00:00Z" },
                  { kind: "value", label: "Failed today", value: "3", tone: "warn" },
                  { kind: "link", label: "Open", url: "https://example.com/run" }] } }],
    ...overrides,
  };
}

// The real glance marks a pool `measured` and every window `kind: "window"`; the menu bar title reads both.
function measured(doc) {
  for (const pool of doc.pools) {
    if (pool.measured === undefined) pool.measured = pool.used_percent != null && (pool.limits || []).length > 0;
    for (const limit of pool.limits || []) if (limit.kind === undefined) limit.kind = "window";
  }
  return doc;
}

function build(documentData, preferences) {
  const context = sandbox();
  const doc = measured(documentData || glance());
  const prefs = preferences || { show: "used", tabs: ["overview", "claude", "codex", "copilot", "other"],
                                 tiles: {}, hidden_tiles: {}, hidden_tabs: [] };
  vm.runInContext("window.__doc = " + JSON.stringify(doc) + "; window.__prefs = " + JSON.stringify(prefs) + ";", context);
  vm.runInContext("window.buildModel(window.__doc, window.__prefs)", context);
  return context;
}

const render = (context, tab, order, mode) =>
  vm.runInContext(`window.renderPanel("B", ${JSON.stringify(tab)}, "light", { order: ${order ? JSON.stringify(order) : "null"}, mode: ${JSON.stringify(mode || "used")} })`, context);

test("the panel displays the active spend policy and reads its choices from glance", () => {
  const context = build(glance({
    subscriptions: [{ id: "codex", level: "priority", pools: ["codex"] }],
    spend_levels: [{ id: "high", label: "High" }, { id: "priority", label: "Priority" }, { id: "forced", label: "Max" }],
  }));
  assert.equal(Array.from(context.window.VM.spendLevels, (level) => level.id).join(","), "high,priority,forced");
  assert.match(render(context, "codex"), /data-subscription="codex" data-level="priority"><span>Priority<\/span>/);
});

test("the plan label is the overlay plan's name without the vendor word the header already says", () => {
  const context = build();
  const vmModel = context.window.VM;
  assert.equal(vmModel.tabs.claude.plan, "Max 20x");
  assert.equal(vmModel.tabs.codex.plan, "Pro");
  const ultra = glance();
  ultra.pools[0].plan = { name: "Claude Ultra" };
  assert.equal(build(ultra).window.VM.tabs.claude.plan, "Ultra");
  // Another vendor's word stays: an Antigravity header does not make "Google AI Pro" redundant.
  const agy = glance();
  agy.pools.push({ pool: "antigravity-gemini", label: "Antigravity · Gemini", used_percent: 62,
                   plan: { name: "Google AI Pro" },
                   limits: [{ name: "five_hour", title: "5-hour", minutes: 300, used_percent: 62, active: true, resets: "today 16:15" }] });
  const prefs = { show: "used", tabs: ["overview", "antigravity"], tiles: {}, hidden_tiles: {}, hidden_tabs: [] };
  assert.equal(build(agy, prefs).window.VM.tabs.antigravity.plan, "Google AI Pro");
  assert.equal(build(agy, prefs).window.VM.tabs.antigravity.title, "AGY");
  assert.equal(build(agy, prefs).window.VM.tabs.antigravity.fullTitle, "Antigravity");
});

test("AGY's main window excludes third-party pools even when they arrive first and share a window key", () => {
  const pools = ["antigravity-3p", "antigravity-gemini"].map((id,i) => ({
    pool:id, label:"Antigravity · " + (i ? "Gemini" : "Claude and GPT"),
    limits:[{name:"weekly", title:"Weekly", minutes:10080, used_percent:i ? 43 : 100, reset_at:"2026-11-28T10:31:00Z"}]
  }));
  const prefs = {tabs:["overview","antigravity"], tiles:{}, hidden_tiles:{}};
  const context = build(glance({pools}), prefs), model = context.window.VM;
  assert.equal(model.overview.antigravity.row.used, 43);
  assert.equal(model.tabs.antigravity.badge, null);
  assert.match(model.overview.antigravity.warning, /^Claude and GPT used up · resets Sat/);
  assert.equal(model.verdict.words, model.overview.antigravity.warning);
  assert.deepEqual(Array.from(model.upcoming, r => r.window), ["Gemini weekly","Claude and GPT weekly"]);
  assert.match(render(context,"overview",["providers"]), /class="owarning">Claude and GPT used up/);
  assert.match(render(context,"antigravity",[]), /data-tab-id="antigravity"[\s\S]*?width:43%/);
  // A resold pool is the main one only if the tab contains no own pool at all.
  assert.equal(build(glance({pools:[pools[0]]}), prefs).window.VM.overview.antigravity.row.used,100);
  pools[0].limits[0] = {...pools[0].limits[0],name:"session",title:"5-hour",minutes:300};
  assert.ok(build(glance({pools}),prefs).window.VM.upcoming.some(r => r.window === "Claude and GPT 5-hour"));
  pools[1].limits[0].used_percent = 100;
  const full = build(glance({pools}), prefs).window.VM;
  assert.equal(full.tabs.antigravity.badge.word,"Used up");
  assert.equal(full.overview.antigravity.warning,null);
});

test("Claude's Fable-only week warns at 90% without becoming the provider's headline or badge", () => {
  const doc = glance(), claude = doc.pools[0];
  const [main, fable] = claude.limits;
  main.used_percent = 51; delete main.pace;
  for (const [percent, warning] of [[89,null],[90,"90% used"],[100,"used up"]]) {
    fable.used_percent = percent;
    const model = build(doc).window.VM;
    assert.equal(model.overview.claude.row.used,51);
    assert.equal(model.tabs.claude.badge,null);
    if (warning) {
      assert.ok(model.overview.claude.warning.startsWith("Fable weekly " + warning + " · resets "));
      assert.equal(model.verdict.words, model.overview.claude.warning);
    } else assert.equal(model.overview.claude.warning,null);
  }
  fable.active = false;
  assert.equal(build(doc).window.VM.overview.claude.warning,null);
});

test("Overview reads the native fixture's plan, share, window-held count and supplied pace", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(ROOT, "menubar/mac/Fixtures/glance-round13.json")));
  doc.generated_at = "2026-11-27T10:02:00Z";
  const fable = doc.pools.find(p => p.pool === "claude").limits.find(l => l.scope);
  fable.pace = {status:"surplus", points:19, words:"19% in surplus"};
  const model = build(doc);
  assert.equal(model.window.VM.tabs.claude.plan, "Max 20x");
  assert.equal(model.window.VM.tabs.claude.updated, "Updated 4 min ago");
  assert.match(render(model, "claude", ["limits"]), /19% surplus/);
  assert.match(render(model, "overview", ["providers"]), /1 held/);
  const spend = render(model, "overview", ["subscriptions"]);
  assert.match(spend, /£183/);
  assert.doesNotMatch(spend, /£183\.00/);
});

test("plan models copy the current ID rather than the pretty or archived name", () => {
  const doc = glance();
  doc.pools[0].models = [{model:"claude:fixture", name:"Friendly name"}, {model:"old", name:"Old", archived:true}];
  const detail = render(build(doc), "claude");
  assert.match(detail, /data-copy-model="claude:fixture"[^>]+><span class="mn">Friendly name/);
  assert.doesNotMatch(detail, /data-copy-model="old"/);
});

test("the Resets tile names itself and its row button is Use", () => {
  const html = render(build(), "claude");
  assert.match(html, /<div class="rhead">Resets<\/div>/);
  assert.match(html, /data-act="ask"[^>]*>Use<\/button>/);
  assert.doesNotMatch(html, /Use reset/);
  // The confirm keeps the contract's words and both buttons.
  const confirmed = vm.runInContext('window.renderPanel("B","claude","light",{order:["limits","resets"],confirm:"weekly"})',
                                    build());
  assert.match(confirmed, /Use the weekly reset\?/);
  assert.match(confirmed, /This can't be undone\./);
  assert.match(confirmed, /Cancel/);
  assert.match(confirmed, /data-act="use"[^>]*>Use<\/button>/);
});

test("a surplus run is the deficit's shape in green, from the fill end to the pace tick", () => {
  const html = render(build(), "claude", ["limits"]);
  assert.match(html, /class="seg-spare"/);
  assert.match(html, /class="seg-deficit"/);
  const css = fs.readFileSync(path.join(PANEL, "panel.css"), "utf8");
  const spare = /\.bar \.seg-spare \{([^}]*)\}/.exec(css)[1];
  assert.match(spare, /repeating-linear-gradient/);          // striped, like the deficit
  assert.doesNotMatch(spare, /top: 25%/);                     // full bar height, not an inset run
});

test("links live in their own tile: usage and cost and status, no Console (the header already opens it)", () => {
  const html = render(build(), "claude", ["links"]);
  assert.match(html, /href="\/usage#claude"[^>]*>Usage and cost/);
  assert.match(html, /href="https:\/\/status\.claude\.com\/"[^>]*>Status/);
  assert.doesNotMatch(html, /Console/);
  assert.doesNotMatch(render(build(), "overview", ["links"]), /Console/);
  // The tokens tile keeps only its number and sparkline; the whole tile goes to the usage page.
  const tokens = render(build(), "claude", ["tokens"]);
  assert.match(tokens, /tokens today/);
  assert.match(tokens, /class="spark"/);
  assert.match(tokens, /data-href="\/usage#claude"/);
  assert.doesNotMatch(tokens, /Usage and cost/);
});

test("Status is a tile, not a pinned line: an incident, or a calm word, linked to the provider's page", () => {
  const troubled = glance();
  troubled.pools[0].incident = { level: "minor", text: "Some users are affected" };
  const context = build(troubled);
  const html = render(context, "claude");
  assert.doesNotMatch(html, /class="foot"/);
  const status = /data-block="status"[\s\S]*?<div class="blk|data-block="status"[\s\S]*$/.exec(html)[0];
  assert.match(status, /Minor issue/);
  assert.match(status, /Some users are affected/);
  assert.match(status, /data-href="https:\/\/status\.claude\.com\/"/);
  assert.match(render(build(), "claude", ["status"]), /No incident reported/);
  // Overview lists every current incident by itself, is not drawn when there is none, and is pinned only when the operator adds it.
  assert.match(render(context, "overview", ["status"]), /Claude<\/b> · Minor issue/);
  assert.deepEqual([...context.window.blocksFor("overview", "B")], ["alert", "providers", "subscriptions", "tokens", "status", "links"]);
  const quiet = build();
  assert.equal(quiet.window.tileAvailable("overview", "status"), false);
  assert.deepEqual([...quiet.window.blocksFor("overview", "B")], ["alert", "providers", "subscriptions", "tokens", "links"]);
  assert.deepEqual([...quiet.window.defaultTiles("overview")], ["alert", "providers", "subscriptions", "tokens", "links"]);
  const pinned = build(null, { show: "used", tabs: ["overview", "claude"], tiles: { overview: ["alert", "status", "links"] }, hidden_tiles: {} });
  assert.equal(pinned.window.tileAvailable("overview", "status"), true);
  assert.match(render(pinned, "overview", ["status"]), /No incidents/);
  // The operator can still turn an incident's Status tile off.
  const hidden = build(troubled, { show: "used", tabs: ["overview", "claude"], tiles: {}, hidden_tiles: { overview: ["status"] } });
  assert.equal(hidden.window.blocksFor("overview", "B").includes("status"), false);
});

test("everything clickable carries an address: limit rows, Overview cards, plugin tiles", () => {
  const html = render(build(), "claude", ["limits"]);
  assert.match(html, /class="lrow hit" data-href="\/#pool-claude" role="link" tabindex="0"/);
  assert.match(render(build(), "overview", ["providers"]), /data-goto="claude"/);
  const prefs = { show: "used", tabs: ["overview", "claude"], tiles: { claude: ["plugin:hello-tile/bar"] }, hidden_tiles: {}, hidden_tabs: [] };
  assert.match(render(build(null, prefs), "claude"), /class="ptile hit" data-href="https:\/\/example\.com\/run"/);
});

test("the preferences file decides which tiles exist, in which order", () => {
  const prefs = { show: "left", tabs: ["overview", "codex", "claude"],
                  tiles: { claude: ["links", "limits", "resets"], codex: ["links"] },
                  hidden_tiles: { claude: ["resets"] }, hidden_tabs: [] };
  const context = build(null, prefs);
  const model = context.window.VM;
  assert.deepEqual([...model.order], ["codex", "claude"]);     // the operator's tab order, minus absent ids
  const claude = render(context, "claude", null, "left");
  const tiles = [...claude.matchAll(/data-block="([^"]+)"/g)].map((m) => m[1]);
  assert.deepEqual(tiles, ["links", "limits"]);          // hidden "resets" is not drawn, order kept
  assert.match(claude, /data-mode="left"|16% left|50% left/);
  const hidden = build(null, { ...prefs, hidden_tabs: ["codex"] });
  assert.deepEqual([...hidden.window.VM.order], ["claude"]);
  assert.doesNotMatch(render(hidden, "overview"), /data-tab-id="codex"/);
});

test("a provider tile with nothing to say is not drawn, rather than drawn empty", () => {
  const html = render(build(), "copilot");
  assert.doesNotMatch(html, /data-block="resets"/);
  assert.doesNotMatch(html, /data-block="credits"/);
  assert.doesNotMatch(html, /data-block="policy"/);
  assert.match(html, /data-block="limits"/);
});

test("a plugin tile is drawn with the panel's own parts, and a missing one says so", () => {
  const prefs = { show: "used", tabs: ["overview", "claude"], tiles: { claude: ["limits", "plugin:hello-tile/bar", "plugin:gone/x"] },
                  hidden_tiles: {}, hidden_tabs: [] };
  const html = render(build(null, prefs), "claude");
  assert.match(html, /class="ptile( hit)?"/);
  assert.match(html, /A pace bar/);
  assert.match(html, /Failed today/);
  assert.match(html, /href="https:\/\/example\.com\/run"/);
  assert.match(html, /58% used/);
  // A plugin tile with no reading is not drawn at all; asked for by name, it says why.
  assert.doesNotMatch(html, /data-block="plugin:gone\/x"/);
  const forced = vm.runInContext('window.renderPanel("B","claude","light",{order:["plugin:gone/x"]})', build(null, prefs));
  assert.match(forced, /not enabled or has no reading/);
  // A plugin tile can sit on Overview too, beside the built-in parts.
  const overviewPrefs = { ...prefs, tiles: { overview: ["alert", "plugin:hello-tile/bar"] } };
  const overview = render(build(null, overviewPrefs), "overview");
  assert.match(overview, /data-block="plugin:hello-tile\/bar"/);
  assert.match(overview, /A pace bar/);
});

test("overview keeps the alert, the providers, the subscriptions, the tokens and the links", () => {
  const html = render(build(), "overview");
  const tiles = [...html.matchAll(/data-block="([^"]+)"/g)].map((m) => m[1]);
  assert.deepEqual(tiles, ["alert", "providers", "subscriptions", "tokens", "links"]);   // Status only when there is an incident or it is pinned
  assert.match(html, /Gemini|runs out|Nothing runs out/);
  assert.match(html, /You pay a month/);
  assert.match(html, /≈ \$332|\$332/);
  assert.match(html, /href="\/usage"/);
});

test("nothing external is loaded: only the bundled Commissioner font, no import or remote stylesheet URL", () => {
  for (const file of ["panel.css", "panel.js", "model.js", "render.js", "drag.js", "d2.js", "theme.js", "logos.js", "panel.html"]) {
    const text = fs.readFileSync(path.join(PANEL, file), "utf8");
    assert.doesNotMatch(text, /https?:\/\/(?!status|github|example|www\.w3\.org|api)/, file);  // links are data, not loads
    assert.doesNotMatch(text, /fonts\.googleapis|fonts\.gstatic|@import\s+url/, file);
  }
  const css = fs.readFileSync(path.join(PANEL, "panel.css"), "utf8");
  const faces = [...css.matchAll(/@font-face\s*\{([^}]+)\}/g)].map(m => m[1].match(/url\(([^)]+)\)/)?.[1]);
  assert.deepEqual(faces, ["../fonts/commissioner.woff2"]);
  assert.ok(fs.existsSync(path.join(PANEL, faces[0])));
  assert.match(css, /--face:Face,"Commissioner",system-ui,sans-serif/);
  const html = fs.readFileSync(path.join(PANEL, "panel.html"), "utf8");
  assert.doesNotMatch(html, /<style/);
});

// ---- API pools ------------------------------------------------------------------------------
const OPENROUTER = { pool: "openrouter-free", label: "OpenRouter", measured: false, plan: { name: "Pay as you go" },
  status_url: "https://status.openrouter.ai/", limits: [],
  api: { balance_usd: 1.79, credits_usd: 26, key_limit_usd: 10, key_remaining_usd: 3.39,
         spend: { today_usd: 0, week_usd: 0.09, month_usd: 6.61 }, budget: { monthly_usd: 20, source: "operator" },
         days: [{ date: "2026-11-26", usd: 0.4, requests: 12, tokens: 51000 }, { date: "2026-11-27", usd: 0.1, requests: 3 }],
         top_models: [{ model: "anthropic/claude-sonnet-5.5", usd: 3.1, requests: 221 }],
         source: "openrouter-api", observed_at: "2026-11-27T09:50:00Z", billing_url: "https://openrouter.ai/settings/credits" } };
const GEMINI = { pool: "gemini-metered", label: "Gemini API", measured: false, limits: [],
  api: { spend: { today_usd: 0.42, week_usd: 1.9, month_usd: 3.35 }, days: [{ date: "2026-11-27", usd: 0.42, requests: 5 }],
         source: "local-meter", source_label: "Measured by Crossfeed", observed_at: "2026-11-27T09:50:00Z" } };
const apiPrefs = (extra) => ({ show: "used", tabs: ["overview", "claude", "openrouter-free", "gemini-metered", "other"], tiles: {}, hidden_tiles: {}, hidden_tabs: [], ...extra });
const withApi = () => { const doc = glance(); doc.pools.push(OPENROUTER); doc.pools.splice(doc.pools.findIndex((p) => p.pool === "gemini-metered"), 1, GEMINI); return doc; };

test("an API pool is a tab of its own, not a line in Other", () => {
  const model = build(withApi(), apiPrefs()).window.VM;
  assert.deepEqual([...model.order], ["claude", "openrouter-free", "gemini-metered"]);
  assert.equal(model.tabs["openrouter-free"].title, "OpenRouter");
  assert.equal(model.tabs["gemini-metered"].title, "Gemini API");
  assert.deepEqual([...model.other], []);
  // A pool with an api block and no tab in the preferences still gets one, after the listed ones.
  const unlisted = build(withApi(), apiPrefs({ tabs: ["overview", "claude", "other"] })).window.VM;
  assert.ok(unlisted.order.includes("openrouter-free") && unlisted.order.includes("gemini-metered"));
});

test("the Spend tile paces the month against the operator's budget and says where a local figure comes from", () => {
  const context = build(withApi(), apiPrefs());
  const html = render(context, "openrouter-free", ["spend"]);
  assert.match(html, /\$6\.61 of \$20\.00/);
  assert.match(html, /This month/);
  assert.match(html, /Today <\/span> <b class="num">\$0\.00|Today<\/span> <b class="num">\$0\.00/);
  assert.match(html, /class="tick"/);                                   // the pace tick: the share of the month gone
  const gemini = render(context, "gemini-metered", ["spend"]);
  assert.match(gemini, /Measured by Crossfeed/);
  assert.match(gemini, /No monthly budget/);
  assert.doesNotMatch(gemini, /class="bar"/);                          // no budget, no bar: figures only
  // The operator's own figure in the preferences wins over the one the glance carried, and left mode flips the words.
  const budgeted = build(withApi(), apiPrefs({ budgets: { "gemini-metered": 10, "openrouter-free": 7 } }));
  assert.match(render(budgeted, "gemini-metered", ["spend"]), /\$3\.35 of \$10\.00/);
  assert.match(render(budgeted, "openrouter-free", ["spend"]), /\$6\.61 of \$7\.00/);
  assert.match(render(budgeted, "gemini-metered", ["spend"], "left"), /\$6\.65 left/);
  const over = build(withApi(), apiPrefs({ budgets: { "openrouter-free": 5 } }));
  assert.match(render(over, "openrouter-free", ["spend"]), /Over budget/);
});

test("Balance, Models and Activity draw what the pool reports and nothing else", () => {
  const context = build(withApi(), apiPrefs());
  const balance = render(context, "openrouter-free", ["balance"]);
  assert.match(balance, /Credit[\s\S]*\$26\.00/);
  assert.match(balance, /Left[\s\S]*\$1\.79/);
  assert.match(balance, /Key limit[\s\S]*\$10\.00/);
  assert.match(balance, /data-href="https:\/\/openrouter\.ai\/settings\/credits"/);
  assert.match(render(context, "openrouter-free", ["models"]), /claude-sonnet-5\.5[\s\S]*\$3\.10/);
  assert.match(render(context, "openrouter-free", ["activity"]), /\$0\.10<\/b> <span class="q">today/);
  // Gemini reports no balance and no models: those tiles are not drawn.
  assert.equal(context.window.tileAvailable("gemini-metered", "balance"), false);
  assert.equal(context.window.tileAvailable("gemini-metered", "models"), false);
  assert.equal(context.window.tileAvailable("gemini-metered", "spend"), true);
  assert.deepEqual([...context.window.blocksFor("gemini-metered", "B")], ["spend", "activity", "status", "links"].filter((id) => id !== "status"));
});

const geminiMeter = () => JSON.parse(fs.readFileSync(path.join(ROOT, "menubar/mac/Fixtures/glance-gemini-metered.json"), "utf8"));

test("metered Gemini stays on Overview and More with routing off; keys and Neon are visible on its tab", () => {
  const id = "gemini-metered", doc = geminiMeter();
  const prefs = apiPrefs({ tabs: ["overview", "antigravity", id], limit_policy: { mode: "quiet" } });
  const w = build(doc, prefs).window;
  const overview = render(w, "overview");
  assert.match(overview, /Metered API today[\s\S]*data-goto="gemini-metered"[\s\S]*\$36\.80 est\.[\s\S]*69M tokens[\s\S]*Crossfeed routing is off/);
  assert.equal(overview.match(/Crossfeed routing is off/g).length, 1);
  assert.match(overview, /Antigravity|AGY/);
  assert.match(render(w, "more"), /Gemini API[\s\S]*\$36\.80 est\./);
  const api = render(w, id);
  assert.match(api, /Today[\s\S]*\$36\.80 est\.[\s\S]*Week[\s\S]*\$36\.80 est\.[\s\S]*Month[\s\S]*\$36\.80 est\./);
  for (const text of ["275 observed responses", "69M observed tokens", "Gemini 4 Neon", "Estimated from Pi + Crossfeed logs",
    "Pi receipt replay in progress", "Pi coding", "a12b", "Media", "c34d", "Unattributed", "$33.80 est."]) assert.ok(api.includes(text), text);
  assert.doesNotMatch(api, /op:\/\/|AIza|api_key/);
  assert.equal(w.sparkInfo(id, "activity").figure, "$36.80 est.");
  assert.match(w.VM.barTitle({ extra: "api_spend" }).text, /API \$36\.80 est\. today/);
  const shown = build(doc, { ...prefs, more_tabs: [], budgets: { [id]: 50 } }).window;
  assert.match(render(shown, "overview"), /Metered API today/);
  assert.match(render(shown, id), /\$36\.80 of \$50\.00/);
  const hidden = build(doc, { ...prefs, hidden_tabs: [id] }).window;
  assert.match(render(hidden, "overview"), /href="\/usage#gemini-metered"[\s\S]*\$36\.80 est\./);
  const noSummary = build(doc, { ...prefs, hidden_tiles: { overview: ["metered-api"] } }).window;
  assert.doesNotMatch(render(noSummary, "overview"), /Metered API today/);
  for (const [metric, value] of [["tokens", 68948115], ["requests", 275]]) {
    const chart = build(doc, { ...prefs, tile_options: { [id + "/activity"]: { metric, days: 7 } } }).window.sparkInfo(id, "activity");
    assert.deepEqual([chart.metric, chart.today, chart.days], [metric, value, 7]);
  }
});

test("metered Gemini distinguishes partial, unpriced, zero and missing cost", () => {
  for (const [usd, unpriced, expected] of [[1.50, 20, "≥ $1.50 est."], [null, 275, "Cost unknown"], [0, 0, "$0.00 est."], [null, 0, "–"]]) {
    const doc = geminiMeter(), id = "gemini-metered", meter = doc.pools[0].api;
    meter.spend = { today_usd: usd, today_unpriced: unpriced };
    meter.days[0] = { ...meter.days[0], usd, unpriced };
    meter.keys = [];
    meter.top_models = [];
    const w = build(doc, apiPrefs()).window;
    const html = render(w, id, ["spend"]);
    assert.ok(html.includes(`<b class="num">${expected}</b>`));
    if (usd == null) {
      assert.doesNotMatch(html, /\$0\.00/);
      assert.equal(w.sparkInfo(id, "activity").metric, "requests");
    }
  }
});

test("an API tab's links add Billing, and the usage link goes to the pool", () => {
  const html = render(build(withApi(), apiPrefs()), "openrouter-free", ["links"]);
  assert.match(html, /href="\/usage#openrouter-free"[^>]*>Usage and cost/);
  assert.match(html, /href="https:\/\/status\.openrouter\.ai\/"[^>]*>Status/);
  assert.match(html, /href="https:\/\/openrouter\.ai\/settings\/credits"[^>]*>Billing/);
});

test("the graph offers the metrics a pool has and a 7, 14 or 30 day range, and keeps the operator's choice", () => {
  const model = build(withApi(), apiPrefs({ tile_options: { "openrouter-free/activity": { metric: "requests", days: 7 } } })).window;
  const sp = model.sparkInfo("openrouter-free", "activity");
  assert.equal(sp.metric, "requests");
  assert.equal(sp.days, 7);
  assert.deepEqual([...sp.metrics], ["tokens", "cost", "requests"]);
  assert.match(render(model, "openrouter-free", ["activity"]), /requests today/);
  // A choice the pool cannot honour falls back; a bad range falls back to 14.
  const odd = build(withApi(), apiPrefs({ tile_options: { "gemini-metered/activity": { metric: "tokens", days: 9 } } })).window;
  assert.equal(odd.sparkInfo("gemini-metered", "activity").metric, "cost");
  assert.equal(odd.sparkInfo("gemini-metered", "activity").days, 14);
  // A provider's token tile can show cost when its usage log priced it, over its 30 days.
  const doc = glance();
  doc.pools[0].usage_cost = { today_usd: 1.5, daily: Array.from({ length: 30 }, (_, i) => ({ day: "2026-11-" + String(i % 28 + 1).padStart(2, "0"), tokens: 1000 * (i + 1), usd: 0.1 * (i + 1) })) };
  const costly = build(doc, apiPrefs({ tile_options: { "claude/tokens": { metric: "cost", days: 30 } } })).window;
  const info = costly.sparkInfo("claude", "tokens");
  assert.equal(info.values.length, 30);
  assert.equal(info.metric, "cost");
  assert.match(render(costly, "claude", ["tokens"]), /\$3\.00<\/b> <span class="q">today/);
});

test("observed tokens win over native and API graph data without replacing the dollar series", () => {
  const doc = structuredClone(withApi());
  for (const [id, tile] of [["claude", "tokens"], ["openrouter-free", "activity"]]) {
    const row = doc.pools.find(p => p.pool === id);
    row.tokens = { observed: true, today: 456, days: [123, 456] };
    row.usage_cost = {daily: [{tokens: 4, usd: 1}]};
    const w = build(doc, apiPrefs({tile_options: {[id + "/" + tile]: {metric: "tokens"}}})).window;
    const sp = w.sparkInfo(id, tile);
    assert.deepEqual([...sp.values], [123, 456]);
    assert.match(render(w, id, [tile]), /observed tokens today/);
    assert.ok(sp.metrics.includes("cost"));
  }
});

test("the menu bar title follows icon, text, provider, window, count and extra", () => {
  const model = (menubar) => build(withApi(), apiPrefs({ menubar })).window.VM;
  const base = model({}).barTitle({});
  assert.equal(base.text, "Week 71%");                      // Codex, most in deficit
  assert.equal(base.icon, "provider");
  assert.equal(base.logo, "openai");
  assert.equal(model({}).barTitle({ text: "full" }).text, "Codex Week 71%");
  assert.equal(model({}).barTitle({ text: "number", count: "left" }).text, "29% left");
  assert.equal(model({}).barTitle({ text: "none" }).text, "");
  assert.equal(model({}).barTitle({ icon: "crossfeed" }).icon, "crossfeed");
  assert.equal(model({}).barTitle({ icon: "none", text: "none" }).icon, "crossfeed");   // never an invisible item
  assert.equal(model({}).barTitle({ show: "claude", text: "full" }).text, "Claude Week 50%");
  assert.equal(model({}).barTitle({ show: "claude", text: "full" }).logo, "claude-color");
  assert.equal(model({}).barTitle({ window: "Week", show: "claude", text: "window" }).text, "Week 50%");
  assert.equal(model({}).barTitle({ text: "number", extra: "pace" }).text, "71% · 48% over");
  assert.equal(model({}).barTitle({ show: "claude", text: "number", extra: "reset" }).text, "50% · 4d 3h");
  // a provider with no reading falls back to the most pressed one
  assert.equal(model({}).barTitle({ show: "openrouter-free", text: "number" }).text, "71%");
});

test("settings do something visible: appearance keys, defaults and the page's own words", () => {
  const css = fs.readFileSync(path.join(PANEL, "theme.js"), "utf8");
  assert.match(css, /body\.panelpage\.\$\{theme\}/);        // the page and the sheet take the palette from the chosen theme, not the media query
  const panelCss = fs.readFileSync(path.join(PANEL, "panel.css"), "utf8");
  assert.doesNotMatch(panelCss, /prefers-color-scheme/);
});

test("the panel and the Linux tray title the shared fixture the same way (menubar/title_test.go holds the same table)", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(ROOT, "tests", "fixtures", "panel-r12.json"), "utf8"));
  const prefs = { show: "used", tabs: ["overview", "claude", "codex", "copilot", "openrouter-free", "gemini-metered", "chatgpt-work", "other"], tiles: {}, hidden_tiles: {}, hidden_tabs: [] };
  const model = build(doc, prefs).window.VM;
  const table = [
    [{}, "Week 71%", "provider", "openai"],
    [{ text: "full" }, "Codex Week 71%", "provider", "openai"],
    [{ text: "number", count: "left" }, "29% left", "provider", "openai"],
    [{ show: "claude", text: "full" }, "Claude Week 58%", "provider", "claude-color"],
    [{ window: "5h", text: "full" }, "Claude 5h 41%", "provider", "claude-color"],
    [{ extra: "pace" }, "Week 71% · 48% over", "provider", "openai"],
    [{ extra: "cost" }, "Week 71% · US$11.68 today", "provider", "openai"],
    [{ text: "none" }, "", "provider", "openai"],
    [{ icon: "crossfeed" }, "Week 71%", "crossfeed", "openai"],
    [{ icon: "none" }, "Week 71%", "none", "openai"],
    [{ icon: "none", text: "none" }, "", "crossfeed", "openai"],
    [{ show: "openrouter-free", text: "number" }, "71%", "provider", "openai"],
    [{ icon: "tanks", text: "loud" }, "Week 71%", "provider", "openai"],
  ];
  for (const [choice, text, icon, logo] of table) {
    const got = model.barTitle({ icon: "provider", text: "window", ...choice });
    assert.deepEqual([got.text, got.icon, got.logo], [text, icon, logo], JSON.stringify(choice));
  }
});

// ---- round 12c: held resets, the Castor theme switch, the Resets setting ---------------------------------

function heldGlance(used, held, pace) {
  const doc = glance();
  const weekly = doc.pools[0].limits[0];
  weekly.used_percent = used;
  weekly.resets_held = held;
  weekly.pace = pace || { elapsed_percent: 39.7, status: "deficit", words: "56% in deficit" };
  doc.pools[0].used_percent = used;
  return doc;
}

test("a window with a reset held is never said to run out: the alert line says it is held and offers Use", () => {
  const model = build(heldGlance(96, 1)).window.VM;
  assert.equal(model.verdict.words, "Claude 96% · 🎟️ 1 held");
  assert.equal(model.verdict.tone, "hot");
  assert.deepEqual(JSON.parse(JSON.stringify(model.verdict.use)), { key: "weekly", tab: "claude" });
  assert.doesNotMatch(model.verdict.words, /runs out/i);
  const html = render(build(heldGlance(96, 1)), "overview", ["alert"]);
  assert.match(html, /Claude 96% · 🎟️ 1 held/);
  assert.match(html, /data-act="askgo" data-key="weekly" data-tab="claude">Use<\/button>/);
  assert.doesNotMatch(html, /runs out/i);
  // A used-up window reads the same, with the used-up word.
  assert.equal(build(heldGlance(100, 2)).window.VM.verdict.words, "Claude used up · 🎟️ 2 held");
  // The limit row carries the held mark, and a backend run-out in the pace words cannot reach it.
  const defended = heldGlance(80, 1, { elapsed_percent: 50, status: "deficit", words: "30% in deficit, runs out in 1d 2h", runs_out_in_s: 93600 });
  const row = build(defended).window.VM.tabs.claude.sections[0].rows.find((r) => r.key === "weekly");
  assert.equal(row.runsOut, null);
  assert.equal(row.hot, false);
  const limits = render(build(defended), "claude", ["limits"]);
  assert.match(limits, /pace held"><span class="em">🎟️<\/span> 1 held/);
  assert.doesNotMatch(limits, /Runs out/);
});

test("without a held reset the alert line still says when the tightest window runs out", () => {
  const doc = heldGlance(50, 0, { elapsed_percent: 39.7, status: "deficit", words: "10% in deficit, runs out in 2d 18h", runs_out_in_s: 240235 });
  assert.match(build(doc).window.VM.verdict.words, /runs out in 2d 18h/);
});

test("Use in the alert line opens the reset's own confirmation and never spends it", () => {
  const source = fs.readFileSync(path.join(PANEL, "panel.js"), "utf8");
  const askgo = /act === "askgo"[^\n]*/.exec(source)[0];
  assert.match(askgo, /selectTab\(el\.dataset\.tab\)/);
  assert.match(askgo, /S\.confirm = key/);
  assert.doesNotMatch(askgo, /useReset/);
});

// BR-ROUTE-USAGE-003
test("Pi reader failures stay visible on the dashboard", () => {
  const doc = heldGlance(10, 0);
  doc.notices = [{ kind: "pi_reader", text: "Pi counts may be incomplete." }];
  assert.match(render(build(doc), "overview", ["alert"]), /notice q">Pi counts may be incomplete\.</);
});

test("the automatic-use notice shows under the alert line", () => {
  const doc = heldGlance(10, 0);
  doc.notices = [{ kind: "auto_reset", text: "Used the weekly reset automatically", at: "2026-11-28T10:00:00Z" }];
  assert.match(render(build(doc), "overview", ["alert"]), /notice q">Used the weekly reset automatically</);
});

test("the header has the Castor theme switch next to refresh and settings, showing the current choice", () => {
  const context = build();
  const header = (appearance) => vm.runInContext(`window.renderPanel("B", "claude", "light", { order: [], appearance: ${JSON.stringify(appearance)} })`, context)
    .match(/<span class="ibtns">.*?<\/span><\/div>/s)[0];
  const order = (html) => [...html.matchAll(/data-act="(theme|refresh|settings)"/g)].map((m) => m[1]);
  assert.deepEqual(order(header("system")), ["theme", "refresh", "settings"]);
  const cycle = [["system", "light", "t-system"], ["light", "dark", "t-sun"], ["dark", "system", "t-moon"]];
  const drawings = { "t-system": /<circle cx="12" cy="12" r="9"\/>/, "t-sun": /<circle cx="12" cy="12" r="5\.25"\/>/, "t-moon": /M20\.6 14\.65A9 9 0 0 1 9\.35 3\.4/ };
  for (const [now, next, mark] of cycle) {
    const html = header(now);
    assert.match(html, new RegExp(`aria-label="Theme: ${now}\\. Switch to ${next}"`));
    assert.match(html, /data-theme-toggle/);
    for (const [other, pattern] of Object.entries(drawings)) {
      assert.equal(pattern.test(html), other === mark, `${now} draws only ${mark}`);
    }
  }
  // The same switch in every header: Overview, a provider, Other.
  for (const tab of ["overview", "claude", "other"]) assert.match(render(context, tab, []), /data-act="theme"/);
  const source = fs.readFileSync(path.join(PANEL, "panel.js"), "utf8");
  assert.match(source, /system: "light", light: "dark", dark: "system"/);   // System -> Light -> Dark -> System
});

test("Settings > General has When a limit runs out: Notify / Quiet / Auto with an hours stepper, kept in panel.json", () => {
  const source = fs.readFileSync(path.join(PANEL, "panel.js"), "utf8");
  assert.match(source, /field\("When a limit runs out", seg\("limit_mode", limit\.mode, \[\["notify", "Notify"\], \["quiet", "Quiet"\], \["auto", "Auto"\]\]/);
  assert.match(source, /if reset is over/);
  assert.match(source, /name === "limit_mode"\) p\.limit_policy = \{ \.\.\.limitPolicy\(\), mode:/);
  assert.doesNotMatch(source, /auto_use_resets/);                    // the old Resets row is gone
  assert.match(source, /field\("Appearance"/);                       // the Appearance row stays
});

const moreDoc = () => { const doc = glance(); doc.pools.push(OPENROUTER, { pool: "mystery-pool", label: "Mystery pool", measured: false, limits: [] }); return doc; };
const morePrefs = (extra) => ({ show: "used", tabs: ["overview", "claude", "codex", "copilot", "openrouter-free", "other"],
  tiles: {}, hidden_tiles: {}, hidden_tabs: [], more_tabs: ["copilot", "openrouter-free"], ...extra });

test("the strip ends with one More tab; the tabs in More are not on it", () => {
  const model = build(moreDoc(), morePrefs()).window.VM;
  assert.deepEqual([...model.stripOrder], ["claude", "codex"]);
  assert.deepEqual([...model.moreIds], ["copilot", "openrouter-free"]);
  assert.deepEqual([...model.order].sort(), ["claude", "codex", "copilot", "openrouter-free"].sort());   // the model keeps every placeable tab; the Overview cards use the strip only (next test)
  const html = render(build(moreDoc(), morePrefs()), "claude", []);
  const ids = [...html.matchAll(/data-tab-id="([a-z-]+)"/g)].map((m) => m[1]);
  assert.deepEqual(ids, ["overview", "claude", "codex", "more"]);
  assert.match(html, /data-tab-id="more"[^>]*>.*?<span class="tl">More<\/span>/s);
  assert.doesNotMatch(html, /data-tab-id="other"/);                  // Other is no separate tab any more
  assert.match(html, /class="tab fixed" data-tab-id="more"|class="tab fixed on" data-tab-id="more"/);
});

test("Overview draws a card only for the Shown tabs; what is In More stays out of the first view", () => {
  const html = render(build(moreDoc(), morePrefs()), "overview", ["providers"]);
  const cards = [...html.matchAll(/data-goto="([a-z-]+)"/g)].map((m) => m[1]);
  assert.deepEqual(cards, ["claude", "codex"]);
  const all = render(build(moreDoc(), morePrefs({ more_tabs: [] })), "overview", ["providers"]);
  assert.deepEqual([...all.matchAll(/data-goto="([a-z-]+)"/g)].map((m) => m[1]), ["claude", "codex", "copilot", "openrouter-free"]);
  const empty = render(build(moreDoc(), morePrefs({ more_tabs: ["claude", "codex", "copilot", "openrouter-free"] })), "overview", ["providers"]);
  assert.match(empty, /Your providers are in More\./);
});

test("More is selected while its list or anything in it is open", () => {
  const context = build(moreDoc(), morePrefs());
  const selected = (tab) => [...render(context, tab, []).matchAll(/aria-selected="(true|false)" class="tab[^"]*" data-tab-id="([a-z-]+)"/g)]
    .filter((m) => m[1] === "true").map((m) => m[2]);
  assert.deepEqual(selected("more"), ["more"]);
  assert.deepEqual(selected("copilot"), ["more"]);
  assert.deepEqual(selected("other"), ["more"]);
  assert.deepEqual(selected("claude"), ["claude"]);
  assert.deepEqual(selected("overview"), ["overview"]);
});

test("the More list has a row per tab (logo, name, tightest window), the Other pools, and Add provider last", () => {
  const html = render(build(moreDoc(), morePrefs()), "more");
  const rows = [...html.matchAll(/<(?:button|a) [^>]*class="(?:mrow|addp mrow)"[^>]*>(.*?)<\/(?:button|a)>/gs)].map((m) => m[1]);
  assert.equal(rows.length, 5);                                       // Copilot, OpenRouter, two Other pools (Gemini API has no tab here), Add provider
  assert.match(rows[0], /class="logo"[\s\S]*Copilot[\s\S]*37% used/);
  assert.match(rows[1], /OpenRouter/);
  assert.match(rows[2] + rows[3], /Mystery pool/);
  assert.match(rows[4], /Add provider/);
  assert.match(html, /data-more-id="copilot" data-goto="copilot"/);
  assert.match(html, /data-goto="other"/);
  assert.match(html, /<a class="addp mrow" href="\/#provider-setup"/);
  assert.doesNotMatch(html, /data-grip="morelist"/);                  // the list itself is not a movable tile
  assert.match(html, /<span class="name">More<\/span>/);
});

test("Add provider is the last tile on Overview and links to the console's form", () => {
  const html = render(build(moreDoc(), morePrefs()), "overview");
  assert.match(html, /<a class="addp addtile" href="\/#provider-setup" data-add-provider>/);
  assert.ok(html.indexOf("addtile") > html.lastIndexOf('data-block='));
  assert.doesNotMatch(render(build(moreDoc(), morePrefs()), "claude"), /addtile/);
});

test("an empty More list says how to fill it, and the tab is still there to drop on", () => {
  const bare = moreDoc(); bare.pools = bare.pools.filter((p) => ["claude", "codex", "github-copilot-student"].includes(p.pool));
  const context = build(bare, morePrefs({ more_tabs: [] }));
  assert.match(render(context, "more"), /Drag a tab here to tuck it away\./);
  assert.match(render(context, "claude"), /data-tab-id="more"/);
});

test("with no more_tabs in the file the default More list applies; Off tabs are never in it", () => {
  const prefs = morePrefs(); delete prefs.more_tabs;
  const model = build(moreDoc(), prefs).window.VM;
  assert.deepEqual([...model.moreIds], ["copilot", "openrouter-free"]);   // the default names also gemini and chat; this document has no reading for them
  const off = build(moreDoc(), morePrefs({ hidden_tabs: ["copilot"] })).window.VM;
  assert.deepEqual([...off.moreIds], ["openrouter-free"]);
  assert.ok(!off.tabIds.includes("copilot"));
});

test("every tab the panel can open is named: Overview, the strip, the list, what is in it, and Other", () => {
  const model = build(moreDoc(), morePrefs()).window.VM;
  assert.deepEqual([...model.tabIds], ["overview", "claude", "codex", "more", "copilot", "openrouter-free", "other"]);
  assert.equal(model.tabTitle("more"), "More");
});

test("the strip's More tick follows the tightest tab inside it", () => {
  const model = build(moreDoc(), morePrefs()).window.VM;
  assert.equal(model.moreRow.used, 37);
});

test("used-up notices ride the glance for the clients that announce them; the panel's alert tile shows only the automatic-use line", () => {
  const doc = heldGlance(100, 1);
  doc.notices = [{ kind: "used_up", id: "claude/weekly/x", text: "Claude weekly used up · 🎟️ 1 reset" },
                 { kind: "auto_reset", text: "Used the weekly reset automatically", at: "2026-11-28T10:00:00Z" }];
  const html = render(build(doc), "overview", ["alert"]);
  assert.match(html, /Used the weekly reset automatically/);
  assert.doesNotMatch(html, /weekly used up ·/);
});

test("Crossfeed Chat has its own colour mark, light and dark, not the chat bubble", () => {
  const context = build(moreDoc(), morePrefs({ more_tabs: [] }));
  const model = context.window.VM;
  assert.equal(model.tabs["chatgpt-work"], undefined);                 // no reading in this document
  const doc = glance(); doc.pools.push({ pool: "chatgpt-work", label: "Crossfeed Chat", measured: true, used_percent: 20,
    limits: [{ name: "weekly", title: "Weekly", minutes: 10080, used_percent: 20, active: true, resets: "Thu" }] });
  const chat = build(doc, morePrefs({ more_tabs: [], tabs: ["overview", "claude", "chatgpt-work", "other"] }));
  const lightHtml = vm.runInContext('window.renderPanel("B","chatgpt-work","light",{order:[]})', chat);
  const darkHtml = vm.runInContext('window.renderPanel("B","chatgpt-work","dark",{order:[]})', chat);
  assert.match(lightHtml, /stroke="#14130F"/);
  assert.match(darkHtml, /stroke="#E9E6DF"/);
  assert.doesNotMatch(lightHtml + darkHtml, /M5 3h14a3 3 0 013 3v9/);  // the placeholder bubble
  const logos = vm.runInContext("window.LOGOS", chat);
  assert.match(logos.chat, /#C4552A/);
  assert.match(logos["chat-dark"], /#141311/);
});

// BR-API-003: Crossfeed Chat drives a subscription, so its tab is a plan: run counts and its models, never money.
test("Crossfeed Chat is a plan tab: run counts, GPT-6 Pro first, no spend, balance or budget", () => {
  const doc = glance();
  doc.pools.push({ pool: "chatgpt-work", label: "ChatGPT chats via Crossfeed Chat", measured: false, limits: [],
    plan: { name: "Owner ChatGPT subscription (Chat mode)", billing: "subscription" },
    runs: { today: 7, days: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 3, 0, 7] },
    models: [{ name: "GPT-6 Pro" }, { name: "GPT-6 · Extra High" }, { name: "GPT-6 · High" }, { name: "old", archived: true }] });
  const chat = build(doc, morePrefs({ more_tabs: [], tabs: ["overview", "claude", "chatgpt-work", "other"], budgets: { "chatgpt-work": 40 } }));
  const t = chat.window.VM.tabs["chatgpt-work"];
  assert.equal(t.isApi, false);
  assert.equal(t.api, null);
  assert.equal(t.fullTitle, "Crossfeed Chat");
  assert.deepEqual(Array.from(t.planModels), ["GPT-6 Pro", "GPT-6 · Extra High", "GPT-6 · High"]);
  const html = render(chat, "chatgpt-work");                       // the tab's own default tiles
  assert.match(html, /data-block="models"[\s\S]*GPT-6 Pro/);
  assert.match(html, /7<\/b> <span class="q">requests today/);
  assert.doesNotMatch(html, /\$|No monthly budget|Balance/);
  // control: an API tab in the same document still shows its spend and the budget hint
  const gemini = render(build(withApi(), apiPrefs({})), "gemini-metered", ["spend"]);
  assert.match(gemini, /No monthly budget/);
});

// BR-CHAT-USAGE-001
function chatWithAllowance(count, preferences = {}) {
  const doc = glance();
  doc.pools.push({ pool: "chatgpt-work", measured: false, limits: [{
    kind: "count", name: "gpt6-pro", title: "GPT-6 Pro", estimated: true, used_count: count, allowance: 30,
    used_percent: count / 30 * 100, note: "Only Crossfeed starts count; rolling 7 days.",
  }], runs: { today: 1, last_7d: 34, day: "2026-11-27", days: [...Array(12).fill(0), 2, 1] } });
  const ctx = build(doc, morePrefs({ tabs: ["overview", "claude", "chatgpt-work", "other"], ...preferences }));
  ctx.window.location = { pathname: "/overview" };
  return ctx;
}

test("Crossfeed Chat has its own arrangable Overview tile and a 14-day chats chart on its tab", () => {
  const ctx = chatWithAllowance(26, { more_tabs: ["chatgpt-work"], tile_options: { "chatgpt-work/activity": { days: 7 } } });
  const overview = render(ctx, "overview");
  assert.match(overview, /data-block="provider:chatgpt-work"[\s\S]*Crossfeed Chat[\s\S]*26 of ~30 this week/);
  assert.match(overview, /1 chat today · 34 this week/);
  assert.doesNotMatch(overview, /class="seg-fill seg-warning"/);
  const html = render(ctx, "chatgpt-work");
  assert.match(html, /Estimated allowance/);
  assert.match(html, /<summary title="Only Crossfeed starts count; rolling 7 days\."/);
  assert.match(html, /Chats started per day/);
  assert.match(html, /Last 14 days/);
  assert.match(html, /data-label="27 Nov · 1 chat"/);
  assert.match(html, /data-label="26 Nov · 2 chats"/);
  assert.match(html, /class="today"/);
  assert.equal((html.match(/data-point="/g) || []).length, 14);
  const hidden = chatWithAllowance(26, { hidden_tiles: { "web-overview": ["provider:chatgpt-work"] } });
  assert.doesNotMatch(render(hidden, "overview"), /data-block="provider:chatgpt-work"/);
  assert.match(render(hidden, "chatgpt-work"), /26 of ~30 this week/);
});

test("confirmed conversations are two uncapped counts on Chat, not jobs or Overview", () => {
  const ctx = chatWithAllowance(26, {hidden_tiles:{"web-overview":["provider:chatgpt-work"]}});
  ctx.window.VM.tabs["chatgpt-work"].chatActivity = {gpt:{today:2,seven_days:5,since:"2026-12-01T10:00:00+01:00"},gemini:null};
  const html = render(ctx,"chatgpt-work");
  assert.match(html,/data-block="chat-starts"[\s\S]*GPT[\s\S]*2 today · 5 in 7 days[\s\S]*Gemini Studio[\s\S]*Not measured/);
  assert.doesNotMatch(render(ctx,"overview"),/data-block="(?:chat-starts|provider:chatgpt-work)"/);
  ctx.window.VM.prefs.hidden_tiles["chatgpt-work"]=["chat-starts"];
  assert.doesNotMatch(render(ctx,"chatgpt-work"),/data-block="chat-starts"/);
});

test("the GPT-6 Pro estimate warns at 90% and never becomes a provider reset window", () => {
  const ctx = chatWithAllowance(27);
  const t = ctx.window.VM.tabs["chatgpt-work"];
  assert.equal(t.chat.pro.hot, true);
  assert.equal(t.main, null);
  assert.equal(t.windows.length, 0);
  assert.ok(!ctx.window.VM.upcoming.some(r => r.title === "Crossfeed Chat"));
  assert.match(render(ctx, "chatgpt-work"), /class="seg-fill seg-warning"/);
  assert.match(render(chatWithAllowance(32), "chatgpt-work"), /32 of ~30 this week/);
  assert.doesNotMatch(render(chatWithAllowance(32), "chatgpt-work"), /Used up|no reset clock/);
});

test("Codex's limit-reset credits are its resets, not funded credits; a billing grant fills the credits tile", () => {
  const data = glance();
  const codex = data.pools.find((p) => p.pool === "codex");
  codex.credits = { balance: 2, unit: "limit resets", expires_at: "2026-12-12T22:44:04Z" };
  codex.billing = { grants: [{ credits: 11714.65, expires_at: "2027-01-01T00:00:00Z", kind: "promotional_credit" }] };
  const html = render(build(data), "codex");
  assert.match(html, /11,714 credits/);
  assert.doesNotMatch(html, />2 credits</);
  delete codex.billing;
  assert.doesNotMatch(render(build(data), "codex"), /data-block="credits"/);
});

test("shared account attribution draws a second bar segment and legend line", () => {
  const data = glance();
  const codex = data.pools.find((p) => p.pool === "codex");
  codex.limits[0].used_percent = 30;
  codex.limits[0].attribution = {
    local_percent: 10,
    other_percent: 20,
    local_tokens: 12000000,
    other_tokens_est: 24000000,
    other_label: "Other / family",
    basis: "quota_deltas",
    shared: true,
  };
  const html = render(build(data), "codex");
  assert.match(html, /class="seg-other"/);
  assert.match(html, /This Mac 10% \(12M\) · Other \/ family 20% \(~24M est\.\)/);
  const ovHtml = render(build(data), "overview");
  assert.match(ovHtml, /class="seg-other"/);
  assert.match(ovHtml, /This Mac 10% \(12M\) · Other \/ family 20% \(~24M est\.\)/);
});

test("overview renders subscription renewals timeline sorted soonest first", () => {
  const data = glance();
  data.subscription_spend = {
    plans: [
      { id: "codex", name: "ChatGPT Pro", amount: "200.00", currency: "USD", operator_usd: "100.00", renews_on: "2027-01-04", renews_in_days: 22 },
      { id: "opencode-go", name: "OpenCode Go", amount: "10.00", currency: "USD", operator_usd: "10.00", renews_on: "2026-12-17", renews_in_days: 4 },
    ],
    monthly: [{ currency: "USD", total: "210.00", operator: "110.00" }],
    usd: { total: "210.00", operator: "110.00" },
  };
  const ctx = build(data);
  assert.deepEqual(Array.from(ctx.VM.renewals, (r) => r.id), ["opencode-go", "codex"]);
  assert.equal(ctx.VM.renewals[0].soon, true);
  assert.equal(ctx.VM.renewals[1].soon, false);
  const html = render(ctx, "overview");
  assert.match(html, /Subscription renewals/);
  assert.match(html, /class="soon"/);
  assert.match(html, /17 Dec · in 4d/);
  assert.match(html, /4 Jan · in 22d/);
  const codexHtml = render(ctx, "codex");
  assert.match(codexHtml, /\$200\/mo · renews 4 Jan \(in 22d\)/);
});

test("panel model gives a secondary Antigravity account subscription its own tab with Gemini and Claude/GPT sections", () => {
  const data = glance();
  data.subscriptions = [
    ...(data.subscriptions || []),
    { id: "antigravity-second", level: "normal" },
  ];
  data.pools.push(
    {
      pool: "antigravity-second-gemini",
      subscription: "antigravity-second",
      label: "Antigravity (second) · Gemini",
      short_label: "AGY · second",
      measured: true,
      limits: [{ kind: "window", name: "g5", title: "5-hour", minutes: 300, used_percent: 20, resets: "today 18:00" }],
    },
    {
      pool: "antigravity-second-3p",
      subscription: "antigravity-second",
      label: "Antigravity (second) · Claude and GPT",
      short_label: "AGY · second",
      measured: true,
      limits: [{ kind: "window", name: "c5", title: "5-hour", minutes: 300, used_percent: 0, reset_unknown: true }],
    },
  );
  const m = build(data).VM;
  assert.ok(m.tabs["antigravity-second"]);
  assert.equal(m.tabs["antigravity-second"].logo, "antigravity-color");
  assert.deepEqual(Array.from(m.tabs["antigravity-second"].sections, (s) => s.title), ["Gemini", "Claude and GPT"]);
});
