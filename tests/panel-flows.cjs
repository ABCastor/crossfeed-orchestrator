// Browser flows for the web panel: the real console serving a fixed glance document (panel_flow_server.py),
// driven by headless Chromium (default) or Playwright WebKit (PANEL_BROWSER=webkit).
// Needs playwright-core and the selected browser; the unit suites run without them.
//
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core CHROME=/usr/bin/google-chrome \
//   RENDERS=/abs/dir node tests/panel-flows.cjs
"use strict";
const { spawn } = require("node:child_process");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");

const ROOT = path.resolve(__dirname, "..");
let playwright;
try { playwright = require(process.env.PLAYWRIGHT_CORE || "playwright-core"); } catch (error) {
  console.log("skip: playwright-core is not installed (set PLAYWRIGHT_CORE)"); process.exit(0);
}
const CHROME = process.env.CHROME || ["/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"].find((p) => fs.existsSync(p));
const engine = process.env.PANEL_BROWSER || "chromium";
if (!["chromium", "webkit"].includes(engine)) throw new Error("PANEL_BROWSER must be chromium or webkit");
if (engine === "chromium" && !CHROME) { console.log("skip: no Chrome or Chromium found (set CHROME)"); process.exit(0); }
const RENDERS = process.env.RENDERS || "";
if (RENDERS) fs.mkdirSync(RENDERS, { recursive: true });

let passed = 0;
const failures = [];
async function flow(name, fn) {
  if (process.env.ONLY && !new RegExp(process.env.ONLY, "i").test(name)) return;   // ONLY=regex runs the flows whose name matches
  try { await fn(); passed += 1; console.log("ok   " + name); } catch (error) { failures.push(name); console.log("FAIL " + name + "\n     " + String(error.stack || error).split("\n").slice(0, 4).join("\n     ")); }
}

function startServer(work) {
  return new Promise((resolve, reject) => {
    const child = spawn("python3", [path.join(ROOT, "tests", "panel_flow_server.py"), path.join(ROOT, "tests", "fixtures", "panel-r12.json"), work],
      { cwd: ROOT, stdio: ["pipe", "pipe", "inherit"] });
    let buffer = "";
    child.stdout.on("data", (chunk) => {
      buffer += chunk;
      const line = buffer.split("\n")[0];
      if (line && buffer.includes("\n")) { try { resolve({ child, info: JSON.parse(line) }); } catch (error) { reject(error); } }
    });
    child.on("exit", (code) => reject(new Error("server exited " + code)));
  });
}

(async () => {
  const work = fs.mkdtempSync(path.join(os.tmpdir(), "panel-flows-"));
  const { child, info } = await startServer(work);
  const base = `http://127.0.0.1:${info.port}`;
  const browser = await playwright[engine].launch(engine === "webkit" ? { headless: true }
    : { executablePath: CHROME, args: ["--no-sandbox"], headless: true });
  console.log(`Browser: ${engine} ${browser.version()}`);
  const prefsOnDisk = () => JSON.parse(fs.readFileSync(info.prefs, "utf8"));
  const resetPrefs = () => { try { fs.unlinkSync(info.prefs); } catch (error) { /* none yet */ } };

  async function open(options = {}, hash = "") {
    const context = await browser.newContext({ viewport: { width: 330, height: options.widget ? 640 : 900 }, colorScheme: options.scheme || "light", deviceScaleFactor: 2 });
    if (options.widget) await context.addInitScript(() => document.addEventListener("DOMContentLoaded", () => document.documentElement.classList.add("widget-host")));
    const page = await context.newPage();
    page.on("pageerror", (error) => { if (/ViewTransition/.test(String(error))) return; console.log("     pageerror: " + error); failures.push("pageerror: " + error); });
    if (process.env.DEBUG) page.on("console", (message) => console.log("     console." + message.type() + ": " + message.text()));
    await page.goto(base + info.login + "&next=/panel");
    if (hash) { await page.goto(base + "/panel" + hash); }
    await page.waitForFunction(() => window.__ready === true);
    return { page, context };
  }
  // A tab on the strip is clicked there; one folded into More is opened through More and its row.
  const tab = async (page, id) => {
    if (await page.locator(`.tab[data-tab-id="${id}"]`).count()) return page.click(`.tab[data-tab-id="${id}"]`);
    if ((await page.getAttribute(".panel", "data-tab")) !== "more") await page.click('.tab[data-tab-id="more"]');
    return page.click(`.mrow[data-goto="${id}"]`);
  };
  const stripIds = (page) => page.$$eval(".tab", (els) => els.map((e) => e.dataset.tabId));
  const moreIds = (page) => page.$$eval(".mrow[data-more-id]", (els) => els.map((e) => e.dataset.moreId));
  // A scripted mouse drag: press at one point, move in steps (the pointer events the panel listens to), release at the other.
  const drag = async (page, from, to) => {
    await page.mouse.move(from.x, from.y); await page.mouse.down();
    for (let i = 1; i <= 12; i++) await page.mouse.move(from.x + (to.x - from.x) * i / 12, from.y + (to.y - from.y) * i / 12);
    await page.waitForTimeout(60);
  };
  const centre = async (page, selector) => { const b = await page.locator(selector).first().boundingBox(); return { x: b.x + b.width / 2, y: b.y + b.height / 2 }; };
  const text = (page, selector) => page.locator(selector).first().innerText();
  const shot = async (page, name, scheme) => { if (RENDERS) await page.screenshot({ path: path.join(RENDERS, `${name}-${scheme}.png`), fullPage: true }); };

  await flow("phone settings open at the gear and Overview tiles can be hidden and restored", async () => {
    resetPrefs();
    const { page, context } = await open();
    try {
      await page.goto(base + '/overview'); await page.waitForFunction(() => window.__ready === true);
      for (const width of [320, 390]) {
        await page.setViewportSize({ width, height: 844 });
        const gear = page.locator('[data-act="settings"]');
        await gear.click();
        const placement = await page.evaluate(() => {
          const box = s => document.querySelector(s).getBoundingClientRect();
          return [box('#settings').top - box('[data-act="settings"]').bottom, box('#settings h2').bottom, window.innerHeight];
        });
        assert.ok(placement[0] >= 0 && placement[0] <= 48 && placement[1] < placement[2], JSON.stringify(placement));
        await page.click('[data-page="tiles"]');
        const toggle = page.locator('[data-toggle="links"]');
        await toggle.click(); await page.waitForFunction(() => !document.querySelector('[data-block="links"]'));
        await toggle.click(); await page.waitForSelector('[data-block="links"]', { state:'attached' });
        await gear.click(); assert.equal(await page.locator('#settings').count(), 0);
      }
      await page.setViewportSize({ width: 1440, height: 900 }); await page.click('[data-act="settings"]');
      assert.equal(await page.locator('#host + #sheet > #settings').count(), 1, 'desktop placement unchanged');
    } finally { await context.close(); }
  });

  await flow("phone reset actions stay compact without shrinking their tap targets", async () => {
    resetPrefs();
    const { page, context } = await open();
    try {
      await page.goto(base + "/overview");
      await page.waitForFunction(() => window.__ready === true);
      await tab(page, "claude");
      for (const width of [320, 390, 1440]) {
        await page.setViewportSize({ width, height: 844 });
        const ask = page.locator('.rrow [data-act="ask"]').first();
        const check = async (control) => {
          const box = await control.evaluate(e => { const r = e.getBoundingClientRect(), chip = getComputedStyle(e, "::before");
            return { width:r.width, height:r.height, chip:chip.content !== "none", inkW:parseFloat(chip.width), inkH:parseFloat(chip.height) }; });
          if (width <= 390) {
            assert.ok(box.width >= 44 && box.height >= 44, "finger target");
            assert.ok(box.chip && box.inkW < box.width && box.inkW < 52 && box.inkH <= 28, "compact visible chip");
          } else assert.equal(box.chip, false, "desktop style unchanged");
        };
        await check(ask); await ask.click(); await check(page.locator('.confirm [data-act="use"]'));
        await page.locator('.confirm [data-act="cancel"]').click();
      }
    } finally { await context.close(); }
  });

  await flow("the panel opens with the new tabs and Status, with no Console link in Links", async () => {
    resetPrefs();
    const { page, context } = await open();
    const tabs = await page.$$eval(".tab", (els) => els.map((e) => e.dataset.tabId));
    assert.deepEqual(tabs, ["overview", "claude", "codex", "more"], "the tabs the default keeps in More are not on the strip");
    await tab(page, "claude");
    assert.match(await text(page, '.blk[data-block="status"]'), /Minor issue/);
    assert.equal(await page.locator('.blk[data-block="links"] a').count(), 2);
    assert.doesNotMatch(await text(page, '.blk[data-block="links"]'), /Console/);
    assert.equal(await page.locator(".foot").count(), 0, "no incident is pinned under the header");
    const order = await page.$$eval(".blk", (els) => els.map((e) => e.dataset.block));
    assert.deepEqual(order.slice(-2), ["status", "links"]);
    await context.close();
  });

  await flow("Appearance: Dark and Light override the system and persist across a reload", async () => {
    resetPrefs();
    const { page, context } = await open({ scheme: "light" });
    await page.click('[data-act="settings"]');
    await page.click('[data-set="appearance"][data-value="dark"]');
    await page.waitForFunction(() => document.body.classList.contains("dark"));
    assert.ok(await page.locator(".panel.dark").count());
    assert.ok(await page.locator(".sheet.dark").count());
    await page.waitForTimeout(300);
    assert.equal(prefsOnDisk().appearance, "dark");
    await page.reload(); await page.waitForFunction(() => window.__ready === true);
    assert.ok(await page.locator(".panel.dark").count(), "dark survives a reload while the browser says light");
    await page.click('[data-act="settings"]');
    await page.click('[data-set="appearance"][data-value="light"]');
    await page.waitForFunction(() => document.body.classList.contains("light"));
    await page.click('[data-set="appearance"][data-value="system"]');
    await page.waitForTimeout(300);
    assert.equal(prefsOnDisk().appearance, "system");
    await context.close();
    const dark = await open({ scheme: "dark" });
    assert.ok(await dark.page.locator(".panel.dark").count(), "system follows a dark browser");
    await dark.context.close();
  });

  await flow("Theme switch in the header: System, Light, Dark in turn, the page follows, panel.json keeps it, a reload keeps it", async () => {
    resetPrefs();
    const { page, context } = await open({ scheme: "dark" });
    const toggle = '.hd [data-act="theme"]';
    const order = await page.$$eval(".hd .ibtns [data-act]", (els) => els.map((e) => e.dataset.act));
    assert.deepEqual(order, ["theme", "refresh", "settings"]);
    assert.match(await page.getAttribute(toggle, "aria-label"), /^Theme: system\. Switch to light$/);
    assert.ok(await page.locator(".panel.dark").count(), "System follows the dark browser");
    const drawn = () => page.$$eval(`${toggle} svg circle, ${toggle} svg path`, (els) => els.map((e) => e.getAttribute("r") || (e.getAttribute("d") || "").slice(0, 12)).join(","));
    const system = await drawn();
    await page.click(toggle);
    await page.waitForFunction(() => document.body.classList.contains("light"));
    assert.match(await page.getAttribute(toggle, "aria-label"), /^Theme: light\. Switch to dark$/);
    assert.ok(await page.locator(".panel.light").count(), "Light overrides the dark browser");
    assert.notEqual(await drawn(), system, "the icon follows the choice");
    await page.waitForTimeout(300);
    assert.equal(prefsOnDisk().appearance, "light");
    await page.click(toggle);
    await page.waitForFunction(() => document.body.classList.contains("dark"));
    assert.match(await page.getAttribute(toggle, "aria-label"), /^Theme: dark\. Switch to system$/);
    await page.waitForTimeout(300);
    assert.equal(prefsOnDisk().appearance, "dark");
    await page.reload(); await page.waitForFunction(() => window.__ready === true);
    assert.match(await page.getAttribute(toggle, "aria-label"), /^Theme: dark\./, "the choice survives a reload");
    await page.click(toggle);
    await page.waitForTimeout(300);
    assert.equal(prefsOnDisk().appearance, "system");
    assert.equal(await page.getAttribute(toggle, "aria-label"), "Theme: system. Switch to light");
    // The Appearance row in Settings shows the same value.
    await page.click('[data-act="settings"]');
    assert.equal(await page.getAttribute('[data-set="appearance"][data-value="system"]', "aria-pressed"), "true");
    await page.click('[data-set="appearance"][data-value="light"]');
    assert.match(await page.getAttribute(toggle, "aria-label"), /^Theme: light\./);
    await shot(page, "theme-switch", "light");
    await context.close();
  });

  await flow("Settings > General: When a limit runs out is Notify, Quiet or Auto with an hours stepper, and it persists", async () => {
    resetPrefs();
    const { page, context } = await open();
    await page.click('[data-act="settings"]');
    const pressed = (mode) => page.getAttribute(`[data-set="limit_mode"][data-value="${mode}"]`, "aria-pressed");
    assert.deepEqual([await pressed("notify"), await pressed("quiet"), await pressed("auto")], ["true", "false", "false"]);
    assert.equal(await page.locator("[data-hours]").count(), 0, "the stepper appears with Auto only");
    assert.doesNotMatch(await text(page, ".sheet"), /Ask first|Use when used up/);
    await page.click('[data-set="limit_mode"][data-value="quiet"]');
    await page.waitForTimeout(300);
    assert.deepEqual(prefsOnDisk().limit_policy, { mode: "quiet", min_hours: 12 });
    assert.equal(prefsOnDisk().auto_use_resets, undefined, "the older key is not written");
    await page.click('[data-set="limit_mode"][data-value="auto"]');
    assert.match(await text(page, ".sheet .stepper-row"), /if reset is over\s*−\s*12 h\s*\+\s*away/);
    await page.click('[data-hours="1"]'); await page.click('[data-hours="1"]');
    await page.click('[data-hours="-1"]');
    await page.waitForTimeout(300);
    assert.deepEqual(prefsOnDisk().limit_policy, { mode: "auto", min_hours: 13 });
    for (let i = 0; i < 11; i++) await page.click('[data-hours="1"]');       // 14..24, then 12-hour steps
    assert.match(await text(page, ".stepper output"), /^24 h$/);
    await page.click('[data-hours="1"]'); await page.click('[data-hours="1"]');
    assert.match(await text(page, ".stepper output"), /^48 h$/);
    await page.waitForTimeout(300);
    await page.reload(); await page.waitForFunction(() => window.__ready === true);
    await page.click('[data-act="settings"]');
    assert.equal(await pressed("auto"), "true");
    assert.match(await text(page, ".stepper output"), /^48 h$/);
    await page.click('[data-set="limit_mode"][data-value="notify"]');
    await page.waitForTimeout(300);
    assert.deepEqual(prefsOnDisk().limit_policy, { mode: "notify", min_hours: 48 }, "the hours are remembered while Notify hides the stepper");
    assert.equal(await page.locator("[data-hours]").count(), 0);
    await context.close();
  });

  await flow("an older panel.json that says auto_use_resets: when_used_up opens as Auto and loses the old key on the next write", async () => {
    resetPrefs();
    fs.writeFileSync(info.prefs, JSON.stringify({ schema: 1, auto_use_resets: "when_used_up" }));
    const { page, context } = await open();
    await page.click('[data-act="settings"]');
    assert.equal(await page.getAttribute('[data-set="limit_mode"][data-value="auto"]', "aria-pressed"), "true");
    await page.click('[data-set="show"][data-value="left"]');
    await page.waitForTimeout(300);
    assert.equal(prefsOnDisk().auto_use_resets, undefined);
    assert.deepEqual(prefsOnDisk().limit_policy, { mode: "auto", min_hours: 12 });
    await context.close();
  });

  await flow("Menu bar: a live preview changes with icon and text, and each choice persists", async () => {
    resetPrefs();
    const { page, context } = await open();
    await page.click('[data-act="settings"]');
    await page.click('[data-page="menubar"]');
    const before = await text(page, ".bpreview .bt");
    assert.match(before, /^[A-Za-z0-9]+ \d+%/);
    assert.ok(await page.locator(".bpreview .bi .logo").count(), "the default icon is the provider's logo");
    await page.click('[data-set="mb.icon"][data-value="crossfeed"]');
    assert.ok(await page.locator(".bpreview .mark").count());
    await page.click('[data-set="mb.icon"][data-value="none"]');
    assert.equal(await page.locator(".bpreview .bi *").count(), 0);
    await page.click('[data-set="mb.icon"][data-value="provider"]');
    await page.click('[data-set="mb.text"][data-value="full"]');
    assert.match(await text(page, ".bpreview .bt"), /^Codex Week 71%$/);
    await page.click('[data-set="mb.text"][data-value="number"]');
    assert.equal(await text(page, ".bpreview .bt"), "71%");
    await page.click('[data-set="mb.count"][data-value="left"]');
    assert.equal(await text(page, ".bpreview .bt"), "29% left");
    await page.selectOption('[data-set-select="mb.show"]', "claude");
    assert.equal(await text(page, ".bpreview .bt"), "42% left");
    await page.click('[data-set="mb.text"][data-value="number"]');
    await page.click('[data-set="mb.extra"][data-value="reset"]');
    assert.match(await text(page, ".bpreview .bt"), /^42% left · \d+d \d+h$/, "the reset after the number");
    await page.click('[data-set="mb.reset"][data-value="clock"]');
    assert.match(await text(page, ".bpreview .bt"), /^42% left · (Mon|Tue|Wed|Thu|Fri|Sat|Sun) \d\d:\d\d$/, "the same reset as a clock time");
    await page.click('[data-set="mb.extra"][data-value="none"]');
    await page.click('[data-set="mb.text"][data-value="none"]');
    assert.equal(await text(page, ".bpreview .bt"), "");
    await page.waitForTimeout(300);
    const saved = prefsOnDisk().menubar;
    assert.deepEqual([saved.icon, saved.text, saved.count, saved.show], ["provider", "none", "left", "claude"]);
    await page.reload(); await page.waitForFunction(() => window.__ready === true);
    await page.click('[data-act="settings"]'); await page.click('[data-page="menubar"]');
    assert.equal(await page.locator('[data-set="mb.count"][aria-pressed="true"]').getAttribute("data-value"), "left");
    await context.close();
  });

  await flow("Refresh: on open reads again when older than a minute; the interval and the toggle persist", async () => {
    resetPrefs();
    const calls = async (page) => (await (await page.request.get(base + "/panel.json")).json()).__refresh_calls;
    const first = await open();
    await first.page.waitForFunction(() => !document.querySelector(".ibtn.spin"));
    await first.page.waitForTimeout(400);
    const afterOpen = await calls(first.page);
    assert.ok(afterOpen >= 1, "an old reading is read again when the page opens");
    await first.context.close();
    const second = await open();
    await second.page.waitForTimeout(500);
    assert.equal(await calls(second.page), afterOpen, "a reading under a minute old is not read again");
    await second.page.click('[data-act="settings"]');
    await second.page.click('[data-toggle-refresh]');
    await second.page.click('[data-set="every"][data-value="15"]');
    await second.page.waitForTimeout(300);
    assert.deepEqual(prefsOnDisk().refresh, { on_open: false, every_minutes: 15 });
    await second.page.click('[data-set="every"][data-value="0"]');
    await second.page.waitForTimeout(300);
    assert.equal(prefsOnDisk().refresh.every_minutes, 0);
    await second.context.close();
  });

  await flow("Refresh button turns while it reads and the page redraws", async () => {
    resetPrefs();
    const { page, context } = await open();
    await page.waitForTimeout(500);
    const before = await page.evaluate(() => fetch("/panel.json").then((r) => r.json()).then((d) => d.__refresh_calls));
    await page.click('[data-act="refresh"]');
    await page.waitForTimeout(500);
    const after = await page.evaluate(() => fetch("/panel.json").then((r) => r.json()).then((d) => d.__refresh_calls));
    assert.equal(after, before + 1);
    await context.close();
  });

  await flow("Open on: Last used follows the last tab; a named tab wins; the setting persists", async () => {
    resetPrefs();
    let { page, context } = await open();
    await tab(page, "copilot");
    await page.waitForTimeout(400);
    assert.equal(prefsOnDisk().last_tab, "copilot");
    await context.close();
    ({ page, context } = await open());
    assert.equal(await page.getAttribute(".panel", "data-tab"), "copilot", "the menu opens where it was left");
    await page.click('[data-act="settings"]');
    await page.selectOption('[data-set-select="open_on"]', "codex");
    await page.waitForTimeout(300);
    assert.equal(prefsOnDisk().open_on, "codex");
    await context.close();
    ({ page, context } = await open());
    assert.equal(await page.getAttribute(".panel", "data-tab"), "codex");
    await context.close();
    ({ page, context } = await open({}, "#tab=claude"));
    assert.equal(await page.getAttribute(".panel", "data-tab"), "claude", "a link that names a tab goes there");
    await context.close();
  });

  await flow("More: the strip ends with it, it opens a list of the folded tabs (logo, name, tightest window), and a row opens its tab", async () => {
    resetPrefs();
    const { page, context } = await open();
    assert.deepEqual(await stripIds(page), ["overview", "claude", "codex", "more"]);
    await page.click('.tab[data-tab-id="more"]');
    assert.equal(await page.getAttribute(".panel", "data-tab"), "more");
    assert.equal(await page.getAttribute('.tab[data-tab-id="more"]', "aria-selected"), "true");
    assert.deepEqual(await moreIds(page), ["copilot", "openrouter-free", "gemini-metered", "chatgpt-work"]);
    const row = await text(page, '.mrow[data-more-id="copilot"]');
    assert.match(row, /Copilot/); assert.match(row, /\d+% used/);
    assert.equal(await page.locator('.mrow[data-more-id="copilot"] .logo svg').count(), 1);
    assert.match(await text(page, ".mlist .addp"), /Add provider/);
    assert.equal(await page.locator(".mlist > *").last().evaluate((el) => el.classList.contains("addp")), true, "Add provider is the last row");
    await page.click('.mrow[data-more-id="copilot"]');
    assert.equal(await page.getAttribute(".panel", "data-tab"), "copilot");
    assert.equal(await page.getAttribute('.tab[data-tab-id="more"]', "aria-selected"), "true", "More stays marked while a tab inside it is open");
    assert.equal(await page.getAttribute('.tab[data-tab-id="claude"]', "aria-selected"), "false");
    assert.match(await text(page, ".hd .name"), /Copilot/);
    await page.waitForTimeout(300);
    assert.equal(prefsOnDisk().last_tab, "copilot");
    await page.click('.tab[data-tab-id="more"]');
    assert.equal(await page.getAttribute(".panel", "data-tab"), "more");
    assert.equal(prefsOnDisk().last_tab, "copilot", "the list is never what the panel reopens on");
    await context.close();
  });

  await flow("a link that names a More tab opens it, and Open on may name one", async () => {
    resetPrefs();
    let { page, context } = await open({}, "#tab=openrouter-free");
    assert.equal(await page.getAttribute(".panel", "data-tab"), "openrouter-free");
    await page.click('[data-act="settings"]');
    const options = await page.$$eval('[data-set-select="open_on"] option', (els) => els.map((e) => e.value));
    assert.ok(options.includes("copilot") && options.includes("claude"));
    await page.selectOption('[data-set-select="open_on"]', "copilot");
    await page.waitForTimeout(300);
    assert.equal(prefsOnDisk().open_on, "copilot");
    await context.close();
    ({ page, context } = await open());
    assert.equal(await page.getAttribute(".panel", "data-tab"), "copilot");
    await context.close();
  });

  await flow("drag a tab onto More: it leaves the strip, joins the list, and it is saved", async () => {
    resetPrefs();
    const { page, context } = await open();
    await page.waitForTimeout(400);
    await drag(page, await centre(page, '.tab[data-tab-id="codex"]'), await centre(page, '.tab[data-tab-id="more"]'));
    assert.equal(await page.locator('.tab[data-tab-id="more"].drop').count(), 1, "More lights up under the dragged tab");
    await page.mouse.up();
    await page.waitForTimeout(500);
    assert.deepEqual(await stripIds(page), ["overview", "claude", "more"]);
    assert.ok(prefsOnDisk().more_tabs.includes("codex"));
    assert.equal(prefsOnDisk().more_tabs.at(-1), "codex");
    await page.click('.tab[data-tab-id="more"]');
    assert.ok((await moreIds(page)).includes("codex"));
    await context.close();
  });

  await flow("drag a row out of the More list onto the strip: the tab comes back where it was dropped", async () => {
    resetPrefs();
    const { page, context } = await open();
    await page.click('.tab[data-tab-id="more"]');
    await page.waitForTimeout(300);
    const from = await centre(page, '.mrow[data-more-id="copilot"]');
    const claude = await page.locator('.tab[data-tab-id="claude"]').boundingBox();
    await drag(page, from, { x: claude.x + 6, y: claude.y + 20 });             // the left half of Claude: before it
    assert.equal(await page.locator(".tabs.dropin").count(), 1, "the strip says it will take the row");
    await page.mouse.up();
    await page.waitForTimeout(500);
    assert.deepEqual(await stripIds(page), ["overview", "copilot", "claude", "codex", "more"]);
    assert.ok(!prefsOnDisk().more_tabs.includes("copilot"));
    assert.deepEqual(prefsOnDisk().tabs.slice(0, 4), ["overview", "copilot", "claude", "codex"]);
    // A row released anywhere else goes nowhere, and a plain click on it still opens the tab.
    await page.click('.tab[data-tab-id="more"]');
    const second = await centre(page, '.mrow[data-more-id="openrouter-free"]');
    await drag(page, second, { x: second.x + 8, y: second.y + 60 });
    await page.mouse.up();
    await page.waitForTimeout(300);
    assert.deepEqual(await stripIds(page), ["overview", "copilot", "claude", "codex", "more"]);
    assert.equal(await page.getAttribute(".panel", "data-tab"), "more", "a drag that goes nowhere does not open the tab");
    await context.close();
  });

  await flow("a tab can be sent to More by its context menu, and Settings > Tabs does the same in three states", async () => {
    resetPrefs();
    const { page, context } = await open();
    await page.click('.tab[data-tab-id="claude"]', { button: "right" });
    await page.click('.cmenu button:has-text("Move to More")');
    await page.waitForTimeout(500);
    assert.deepEqual(await stripIds(page), ["overview", "codex", "more"]);
    await page.click('[data-act="settings"]'); await page.click('[data-page="tabs"]');
    assert.match(await text(page, ".sheet"), /Overview\s*· always shown/);
    assert.match(await text(page, '[data-tab-row="claude"]'), /Shown\s*In More\s*Off/);
    await page.click('[data-tab-state="claude"][data-state="shown"]');
    await page.waitForTimeout(400);
    assert.deepEqual((await stripIds(page)).slice(0, 3), ["overview", "codex", "claude"]);
    await context.close();
  });

  await flow("a used-up notification's Use opens the reset's own confirmation (and never spends it); an unknown key opens nothing", async () => {
    resetPrefs();
    const spent = [];
    let { page, context } = await open({}, "#tab=claude&use=weekly");
    await page.route("**/use-reset", (route) => { spent.push(route.request().postData()); route.fulfill({ status: 200, body: "ok" }); });
    assert.equal(await page.getAttribute(".panel", "data-tab"), "claude");
    assert.equal(await page.locator('.confirm [data-act="use"]').count(), 1, "the confirmation is open");
    assert.match(await text(page, ".confirm"), /Use the weekly reset\?/);
    assert.equal(spent.length, 0, "opening the confirmation spends nothing");
    await context.close();
    ({ page, context } = await open({}, "#tab=claude&use=nope"));
    assert.equal(await page.locator(".confirm").count(), 0);
    await context.close();
  });

  await flow("Add provider: the Overview tile and the last More row open the console's form, open, on arrival", async () => {
    resetPrefs();
    const { page, context } = await open();
    assert.match(await text(page, ".addp.addtile"), /Add provider/);
    assert.equal(await page.locator(".addp.addtile").evaluate((el) => el.getBoundingClientRect().top >= document.querySelector(".blocks").getBoundingClientRect().bottom - 1), true, "the last tile");
    await page.click(".addp.addtile");
    await page.waitForURL(/\/#provider-setup$/);
    await page.waitForSelector("#provider-setup details[open]");
    assert.equal(await page.locator("#provider-setup details").first().evaluate((el) => el.open), true, "the form is open");
    assert.equal(await page.locator('#provider-setup form[action="/provider/add"]').first().isVisible(), true);
    await page.goBack(); await page.waitForFunction(() => window.__ready === true);
    await page.click('.tab[data-tab-id="more"]');
    await page.click(".mlist .addp");
    await page.waitForURL(/\/#provider-setup$/);
    await page.waitForSelector("#provider-setup details[open]");
    await context.close();
  });

  await flow("the sign-in link with next=/#provider-setup lands on the open form", async () => {
    resetPrefs();
    const context = await browser.newContext({ viewport: { width: 900, height: 900 } });
    const page = await context.newPage();
    await page.goto(base + info.login + "&next=" + encodeURIComponent("/#provider-setup"));
    await page.waitForSelector("#provider-setup details[open]");
    assert.match(page.url(), /\/#provider-setup$/);
    assert.equal(await page.locator("#provider-setup details").first().evaluate((el) => el.open), true);
    await context.close();
  });

  await flow("OpenRouter tab: spend against the budget, balance, models, activity, status, links", async () => {
    resetPrefs();
    const { page, context } = await open();
    await tab(page, "openrouter-free");
    const order = await page.$$eval(".blk", (els) => els.map((e) => e.dataset.block));
    assert.deepEqual(order, ["spend", "balance", "models", "activity", "status", "links"]);
    const spend = await text(page, '.blk[data-block="spend"]');
    assert.match(spend, /\$6\.61 of \$20\.00/);
    assert.match(spend, /Today\s+\$0\.00/);
    assert.match(spend, /Month\s+\$6\.61/);
    assert.match(await text(page, '.blk[data-block="balance"]'), /\$1\.79/);
    assert.match(await text(page, '.blk[data-block="balance"]'), /Key limit\s+\$10\.00/);
    assert.match(await text(page, '.blk[data-block="models"]'), /claude-sonnet-5\.5\s+\$3\.10/);
    assert.match(await text(page, '.blk[data-block="activity"]'), /today/);
    assert.ok(await page.locator('.blk[data-block="spend"] .seg-deficit, .blk[data-block="spend"] .seg-spare, .blk[data-block="spend"] .seg-fill').count());
    assert.ok(await page.locator('.blk[data-block="spend"] .tick').count(), "the month's pace tick");
    assert.equal(await page.locator('.blk[data-block="links"] a').count(), 3);
    assert.match(await text(page, '.blk[data-block="links"]'), /Billing/);
    await shot(page, "openrouter-tab", "light");
    await context.close();
  });

  await flow("Gemini API tab: measured by Crossfeed, no budget until the operator sets one, and it persists", async () => {
    resetPrefs();
    const { page, context } = await open();
    await tab(page, "gemini-metered");
    const spend = await text(page, '.blk[data-block="spend"]');
    assert.match(spend, /Measured by Crossfeed/);
    assert.match(spend, /No monthly budget/);
    assert.equal(await page.locator('.blk[data-block="spend"] .bar').count(), 0);
    await page.click('[data-act="budget"]');
    assert.equal(await page.getAttribute('[data-page="budgets"]', "aria-pressed"), "true");
    assert.equal(await page.locator('[data-budget="chatgpt-work"]').count(), 0, "Crossfeed Chat reports no money, so it has no budget");
    assert.ok(await page.locator('[data-budget="openrouter-free"]').count());
    await page.fill('[data-budget="gemini-metered"]', "10");
    await page.press('[data-budget="gemini-metered"]', "Tab");
    await page.waitForTimeout(400);
    assert.equal(prefsOnDisk().budgets["gemini-metered"], 10);
    await page.click('[data-sheet="close"]');
    assert.match(await text(page, '.blk[data-block="spend"]'), /\$3\.35 of \$10\.00/);
    assert.equal(await page.locator('.blk[data-block="spend"] .tick').count(), 1);
    await shot(page, "gemini-api-tab", "light");
    await page.reload(); await page.waitForFunction(() => window.__ready === true);
    await tab(page, "gemini-metered");
    assert.match(await text(page, '.blk[data-block="spend"]'), /\$3\.35 of \$10\.00/);
    await context.close();
  });

  // BR-API-003: Crossfeed Chat is a subscription: run counts and the models it runs, no money.
  await flow("Crossfeed Chat tab shows run counts and GPT-6 Pro first, not invented money", async () => {
    resetPrefs();
    const { page, context } = await open();
    await tab(page, "chatgpt-work");
    assert.match(await text(page, '.blk[data-block="activity"]'), /17 requests today/);
    const models = await text(page, '.blk[data-block="models"]');
    assert.match(models, /^Models\s+GPT-6 Pro/);
    assert.doesNotMatch(models, /\$|runs/);
    assert.equal(await page.locator('.blk[data-block="spend"], .blk[data-block="balance"]').count(), 0);
    await context.close();
  });

  // BR-API-001: the budget is one typed figure; a value outside the rule is refused and nothing is written.
  await flow("a monthly budget is typed: two decimals, above 0, up to 100,000, empty is none", async () => {
    resetPrefs();
    const { page, context } = await open();
    await tab(page, "gemini-metered");
    await page.click('[data-act="budget"]');
    const field = '[data-budget="gemini-metered"]';
    assert.equal(await page.getAttribute(field, "type"), "text");
    assert.equal(await page.locator('.sheet .chip, .sheet [data-budget-choice]').count(), 0, "no preset chips");
    for (const bad of ["12.345", "100001", "0", "-5", "ten"]) {
      await page.fill(field, bad); await page.press(field, "Tab"); await page.waitForTimeout(200);
      assert.match(await text(page, ".acts .note"), /Not saved: above 0, up to 100,000, two decimals at most/, bad);
      assert.equal((prefsOnDisk().budgets || {})["gemini-metered"], undefined, bad);
    }
    await page.fill(field, "49.99"); await page.press(field, "Tab"); await page.waitForTimeout(400);
    assert.equal(prefsOnDisk().budgets["gemini-metered"], 49.99);
    await page.fill(field, "100000"); await page.press(field, "Tab"); await page.waitForTimeout(400);
    assert.equal(prefsOnDisk().budgets["gemini-metered"], 100000);
    await page.fill(field, ""); await page.press(field, "Tab"); await page.waitForTimeout(400);
    assert.equal((prefsOnDisk().budgets || {})["gemini-metered"], undefined);
    await context.close();
  });

  await flow("click targets: tokens to usage, a limit row to its section, Status to the status page, an Overview card to its tab", async () => {
    resetPrefs();
    const { page, context } = await open();
    await page.route("**/usage**", (route) => route.fulfill({ status: 200, contentType: "text/html", body: "<title>usage</title>" }));
    await page.route("**/#pool-**", (route) => route.fulfill({ status: 200, contentType: "text/html", body: "<title>console</title>" }));
    await tab(page, "claude");
    await page.click('.blk[data-block="tokens"] .tokline .tok');
    await page.waitForURL(/\/usage#claude$/);
    await page.goBack(); await page.waitForFunction(() => window.__ready === true);
    await tab(page, "claude");
    await page.click('.blk[data-block="limits"] .lrow');
    await page.waitForURL(/#pool-claude$/);
    await page.goBack(); await page.waitForFunction(() => window.__ready === true);
    await tab(page, "claude");
    await page.context().route("https://status.claude.com/**", (route) => route.fulfill({ status: 200, contentType: "text/html", body: "<title>status</title>" }));
    const [popup] = await Promise.all([page.waitForEvent("popup"), page.click('.blk[data-block="status"] .statline')]);
    assert.match(popup.url(), /^https:\/\/status\.claude\.com\//);
    await popup.close();
    await tab(page, "overview");
    assert.match(await text(page, '.blk[data-block="status"]'), /Claude/);
    await page.click('.ocard[data-goto="codex"]');
    assert.equal(await page.getAttribute(".panel", "data-tab"), "codex");
    await page.click('.tab[data-tab-id="overview"]');
    await page.click('.blk[data-block="tokens"] .tokline .tok');
    await page.waitForURL(/\/usage$/);
    await context.close();
  });

  await flow("the graph is editable: right-click offers metric and range, and the choice persists", async () => {
    resetPrefs();
    const { page, context } = await open();
    await tab(page, "claude");
    const before = await text(page, '.blk[data-block="tokens"]');
    assert.match(before, /tokens today/);
    assert.equal(await page.locator('.blk[data-block="tokens"] .spark rect').count(), 14);
    await page.click('.blk[data-block="tokens"] .tokline', { button: "right" });
    assert.ok(await page.locator(".sparkmenu").count());
    await page.click('.sparkmenu button:has-text("Cost")');
    assert.match(await text(page, '.blk[data-block="tokens"]'), /\$\d+\.\d\d\s+today/);
    await page.click('.blk[data-block="tokens"] .tmore');
    await page.click('.sparkmenu button:has-text("30 days")');
    assert.equal(await page.locator('.blk[data-block="tokens"] .spark rect').count(), 30);
    await page.waitForTimeout(400);
    assert.deepEqual(prefsOnDisk().tile_options["claude/tokens"], { metric: "cost", days: 30 });
    await page.reload(); await page.waitForFunction(() => window.__ready === true);
    await tab(page, "claude");
    assert.equal(await page.locator('.blk[data-block="tokens"] .spark rect').count(), 30);
    // Settings carries the same two choices
    await page.click('[data-act="settings"]'); await page.click('[data-page="tiles"]');
    await page.click('[data-settings-tab="claude"]');
    await page.click('[data-set="so:claude/tokens:metric"][data-value="tokens"]');
    await page.click('[data-set="so:claude/tokens:days"][data-value="7"]');
    await page.click('[data-sheet="close"]');
    assert.equal(await page.locator('.blk[data-block="tokens"] .spark rect').count(), 7);
    assert.match(await text(page, '.blk[data-block="tokens"]'), /tokens today/);
    await context.close();
  });

  await flow("Status: a provider tile hides in Settings; Overview shows it by itself during an incident", async () => {
    resetPrefs();
    const { page, context } = await open();
    await page.click('[data-act="settings"]'); await page.click('[data-page="tiles"]');
    await page.click('[data-settings-tab="claude"]');
    await page.click('[data-toggle="status"]');
    await page.click('[data-sheet="close"]');
    await tab(page, "claude");
    assert.equal(await page.locator('.blk[data-block="status"]').count(), 0, "turned off in Settings");
    await tab(page, "codex");
    assert.match(await text(page, '.blk[data-block="status"]'), /No incident reported/);
    await tab(page, "overview");
    assert.ok(await page.locator('.blk[data-block="status"]').count(), "an incident on Claude shows on Overview");
    await context.close();
  });

  await flow("Settings: tabs on and off, tile order and on/off save as touched", async () => {
    resetPrefs();
    const { page, context } = await open();
    await page.click('[data-act="settings"]'); await page.click('[data-page="tabs"]');
    const state = (id) => page.$$eval(`[data-tab-state="${id}"]`, (els) => els.filter((e) => e.getAttribute("aria-pressed") === "true").map((e) => e.dataset.state)[0]);
    assert.equal(await state("copilot"), "more", "the default keeps Copilot in More");
    assert.equal(await state("claude"), "shown");
    await page.click('[data-tab-state="copilot"][data-state="off"]');
    await page.waitForTimeout(300);
    assert.deepEqual(prefsOnDisk().hidden_tabs, ["copilot"]);
    assert.ok(!prefsOnDisk().more_tabs.includes("copilot"), "Off is not also In More");
    assert.equal(await page.locator('.mrow[data-more-id="copilot"], .tab[data-tab-id="copilot"]').count(), 0);
    await page.click('[data-tab-state="copilot"][data-state="shown"]');
    await page.waitForTimeout(300);
    assert.deepEqual(prefsOnDisk().hidden_tabs, []);
    assert.equal((await stripIds(page)).includes("copilot"), true, "Shown puts it on the strip");
    await page.click('[data-tab-state="copilot"][data-state="more"]');
    await page.waitForTimeout(300);
    assert.equal(prefsOnDisk().more_tabs.at(-1), "copilot", "In More puts it at the end of the list");
    assert.equal((await stripIds(page)).includes("copilot"), false);
    await page.click('[data-page="tiles"]');
    await page.click('[data-settings-tab="claude"]');
    await page.click('[data-move="down"][data-id="limits"]');
    await page.waitForTimeout(300);
    assert.equal(prefsOnDisk().tiles.claude[0], "resets");
    await page.click('[data-page="general"]');
    await page.click('[data-set="show"][data-value="left"]');
    await page.waitForTimeout(300);
    assert.equal(prefsOnDisk().show, "left");
    assert.match(await text(page, ".panel"), /% left/);
    await context.close();
  });

  await flow("Spend policy: the tile's menu posts the level the console writes; Reset order returns a tile order to its default", async () => {
    resetPrefs();
    const { page, context } = await open();
    await tab(page, "claude");
    const posted = [];
    await page.route("**/level", (route) => { posted.push(route.request().postData()); route.fulfill({ status: 200, contentType: "application/json", body: "{}" }); });
    await page.click('.blk[data-block="policy"] [data-act="policy"]');
    const labels = await page.locator(".policymenu button").allTextContents();
    assert.deepEqual(labels.map((label) => label.replace(/^✓ /, "")), ["Off", "Low", "Normal", "High", "Priority", "Max"]);
    const policyMenu = await page.locator(".policymenu").boundingBox();
    const panel = await page.locator(".panel").boundingBox();
    assert.ok(policyMenu.y + policyMenu.height <= panel.y + panel.height, "all six choices fit inside the panel");
    await shot(page, "priority-policy", "light");
    await page.click('.policymenu button:has-text("Priority")');
    await page.waitForTimeout(400);
    assert.equal(posted.length, 1);
    const body = new URLSearchParams(posted[0]);
    assert.deepEqual([body.get("pool"), body.get("level")], ["claude", "priority"]);
    // tile order: move one in Settings, then the tile menu's Reset order brings the default back
    await page.click('[data-act="settings"]'); await page.click('[data-page="tiles"]'); await page.click('[data-settings-tab="claude"]');
    await page.click('[data-move="down"][data-id="limits"]');
    await page.click('[data-sheet="close"]');
    await page.waitForTimeout(300);
    assert.notEqual((await page.$$eval(".blk", (els) => els.map((e) => e.dataset.block)))[0], "limits");
    await page.click('.blk[data-block="limits"] .sech, .blk[data-block="limits"] .lrow', { button: "right" });
    await page.click('.cmenu button:has-text("Reset order")');
    await page.waitForTimeout(500);
    assert.equal((await page.$$eval(".blk", (els) => els.map((e) => e.dataset.block)))[0], "limits");
    assert.equal(prefsOnDisk().tiles.claude[0], "limits");
    await context.close();
  });

  await flow("the console's Settings page: Theme changes the page and survives a reload; Appearance in the panel moves it too", async () => {
    resetPrefs();
    const { page, context } = await open();
    await page.click('[data-act="settings"]'); await page.click('[data-set="appearance"][data-value="dark"]');
    await page.goto(base + "/settings");
    assert.equal(await page.evaluate(() => document.documentElement.dataset.themeChoice), "dark", "the panel's choice reaches the console pages");
    await page.selectOption("select[data-theme-choice]", "light");
    assert.equal(await page.evaluate(() => document.documentElement.dataset.themeChoice), "light");
    await page.reload();
    assert.equal(await page.evaluate(() => document.documentElement.dataset.themeChoice), "light");
    await context.close();
  });

  for (const scheme of ["light", "dark"]) {
    await flow(`compact widget footer stays in reach and refreshes (${scheme})`, async () => {
      fs.writeFileSync(info.prefs, JSON.stringify({ refresh: { on_open: false, every_minutes: 0 } }));
      const { page, context } = await open({ scheme, widget: true });
      const actions = page.locator(".panel-actions");
      assert.deepEqual(await actions.locator(":is(a, button):visible").allTextContents(), ["Open console ↗", "Refresh", "Close"]);
      assert.equal(await actions.getByRole("link", { name: "Close" }).getAttribute("href"), "crossfeed-widget:close");
      assert.equal(await actions.getByRole("link", { name: "Open console" }).getAttribute("href"), "crossfeed-widget:console");
      const box = await actions.boundingBox();
      assert.ok(box.y > 580 && box.y + box.height <= 640);
      assert.ok(await page.locator(".panel-scroll").evaluate(el => el.scrollWidth <= el.clientWidth));
      await shot(page, "widget-overview", scheme);
      await page.click('[data-act="settings"]');
      await page.locator('#settings [data-sheet="close"]').scrollIntoViewIfNeeded();
      assert.equal((await actions.boundingBox()).y, box.y);
      await page.click('#settings [data-sheet="close"]');
      const posted = page.waitForResponse(r => r.url().endsWith("/panel/refresh") && r.request().method() === "POST");
      await actions.getByRole("button", { name: "Refresh" }).click();
      assert.ok((await posted).ok());
      await context.close();
    });
  }

  // ---- standalone panel renders in light and dark ----
  for (const scheme of ["light", "dark"]) {
    await flow(`renders ${scheme}`, async () => {
      resetPrefs();
      const { page, context } = await open({ scheme });
      await page.waitForTimeout(500);
      await shot(page, "overview", scheme);
      await tab(page, "openrouter-free"); await shot(page, "openrouter-tab", scheme);
      await tab(page, "gemini-metered"); await shot(page, "gemini-api-tab", scheme);
      await tab(page, "overview");
      await page.click('.tab[data-tab-id="more"]'); await page.waitForTimeout(200); await shot(page, "more-list", scheme);
      await page.click('.mrow[data-more-id="chatgpt-work"]'); await page.waitForTimeout(200); await shot(page, "crossfeed-chat-tab", scheme);
      await tab(page, "overview");
      await page.click('[data-act="settings"]'); await shot(page, "settings-general", scheme);
      await page.click('[data-set="limit_mode"][data-value="quiet"]'); await page.waitForTimeout(200); await shot(page, "settings-general-quiet", scheme);
      await page.click('[data-set="limit_mode"][data-value="auto"]'); await page.waitForTimeout(200); await shot(page, "settings-general-auto", scheme);
      await page.click('[data-page="tabs"]'); await shot(page, "settings-tabs", scheme);
      await page.click('[data-page="menubar"]'); await shot(page, "settings-menu-bar", scheme);
      await context.close();
    });
  }

  await browser.close();
  child.stdin.end();
  child.kill();
  console.log(`\n${passed} flows passed, ${failures.length} failed`);
  process.exit(failures.length ? 1 : 0);
})().catch((error) => { console.error(error); process.exit(1); });
