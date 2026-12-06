# Running Crossfeed Orchestrator on Linux

Crossfeed uses Python 3 and bash, with no Python packages beyond the standard library. On Linux, configure quota readers for the tools installed on that machine.

## What has been run on Linux

The checks workflow runs the suite on Linux and macOS after a push; its fake CLIs exercise stalls, streams, ignored signals and price checks. On an Ubuntu 24.04 server, the npm install path runs end to end with Python 3.12: `setup` from the packed package, `init` against real Codex and Antigravity sign-ins, `doctor`, `select` reading Codex's real quota, and the console serving its page. The setup, init and selector tests also pass on Python 3.9.

See [Linux coverage](#linux-coverage) for the automated desktop checks and their limits. The wrappers expect procps `ps`, not the BusyBox variant.

## Requirements

- Python 3.9 or newer, bash, jq, and procps (`ps`). Debian and Ubuntu: `sudo apt install python3 jq procps`.
- The CLIs you want to route to, each signed in with its own login (see [roster admission](../skill/references/roster-admission.md)).
- For the test suite only: git, zip and unzip, and Node.js 18 or newer for the console's script test (skipped when `node` is missing).

## Install

```bash
npx -y @abcastor/crossfeed setup
crossfeed doctor
```

Node.js 18 or newer runs `npx`; Debian and Ubuntu: `sudo apt install nodejs npm`, or use your usual Node installer. `setup` installs into `~/.local/share/crossfeed` and puts `crossfeed` in `~/.local/bin`; if that folder is not on your PATH, setup prints the line to add. From a clone instead: `python3 scripts/crossfeed_cli.py setup --link`.

Paths follow XDG: the overlay (your roster) lives in `~/.config/orchestrator/`, runtime state in `~/.local/state/orchestrator/`. Override them with `ACCESS_OVERLAY` and `FLEET_STATE_DIR`.

`crossfeed console --no-open` prints the console's sign-in link instead of opening a browser, which is what you want over SSH (forward the port first: the console listens on 127.0.0.1 only).

## Quota readings

Without a reading, every pool shows UNKNOWN and routing runs at full quality: nothing breaks, the router is simply blind. `doctor` lists which pools have no source. Give each pool a `quota_refresh` block in the overlay, using whichever source you have.

**Codex, with no extra software.** Codex writes the rate-limit headers it receives into its own session files, and `scripts/oracle-codex-local.py` reads the newest one:

```json
"codex": {
  "quota_refresh": {
    "oracle": "command",
    "command": ["python3", "/path/to/crossfeed-orchestrator/scripts/oracle-codex-local.py"],
    "ttl_s": 900
  }
}
```

The reader is covered by synthetic tests; it has not been checked against a real Linux Codex install for this export. If it returns `{"available": false}`, run any Codex command once so a session file exists.

**Everything else: your own command, file or endpoint.** A `command` oracle runs a program that prints JSON; a `file` oracle reads JSON another process keeps fresh; an `http` oracle fetches it from a URL. The shape:

```json
{"windows": {"weekly": {"used_percent": 42, "reset_at": "2026-10-04T07:00:00Z", "window_minutes": 10080}}}
```

or `{"available": false, "reason": "not logged in"}` when there is nothing to report. `window_minutes` lets the router estimate a burn rate; `will_last_to_reset` and `eta_seconds` are used first when your source can compute them.

**Reading the Mac's numbers on the server.** The Mac serves its saved snapshots at `/crossfeed/readings.json` on the tailnet phone view, and the server adopts a pool's reading when it is newer than its own. What crosses is an allow-list, so the numbers the menu shows arrive with it: windows, reset clocks, `resets` (the glance's `limit_resets`), `tokens` and the account-level extras, and nothing else. Configure the puller with `<state>/readings-source.json` `{"url": "https://<mac>.<tailnet>.ts.net:8444/crossfeed/readings.json"}` or `FLEET_READINGS_URL`. A sleeping Mac leaves this machine's own readers in charge.

**CodexBar, if you accept a third-party reader.** [CodexBar](https://github.com/steipete/CodexBar) publishes its own platform-specific installation instructions. It reads quota through existing sessions or browser cookies; it is not a vendor tool. Crossfeed only reads its output. Pools that declare `"oracle": "codexbar"` show as MISSING in `doctor` until it is on PATH. This optional reader has not been run with Crossfeed on Linux for this export.

## The tray and the panel

The desktop tray shows a quota summary. The panel serves the quota and spend cards from the local console's `/panel` page.

**Build and run the tray.** Go 1.23 or newer builds it with `CGO_ENABLED=0`; no GTK or AppIndicator headers are needed. Start it inside a D-Bus desktop session, or add the command to the session's autostart:

```bash
out="$(mktemp -d)"
bash menubar/build.sh "$out"
"$out/Crossfeed" -fleetctl "$PWD/scripts/fleetctl.py"
```

**Optional native window.** On Arch, install `gtk4 webkitgtk-6.0 gtk4-layer-shell` and the C build tools (`base-devel`), then build in the same output directory:

```bash
BUILD_WIDGET=1 HAVE_LAYER_SHELL=1 bash menubar/build.sh "$out"
```

For a regular GTK window, omit `HAVE_LAYER_SHELL=1`. The build needs GTK 4.10 or newer and WebKitGTK 6.0 (packages `libgtk-4-dev libwebkitgtk-6.0-dev` on Debian or Ubuntu), a C compiler, Make and pkg-config. The helper is independent of the Go tray: `make -C menubar/linux-widget OUT="$out/crossfeed-widget"` builds just the helper. Install `crossfeed-widget` beside `Crossfeed` or on its PATH. Install `crossfeed-panel-widget` (the launcher symlink) beside `Crossfeed` and put that directory on the desktop session's PATH.

Primary click toggles the native window on tray hosts that send StatusNotifierItem activation. Use **Open panel** on hosts that open the tray menu instead. `crossfeed-panel-widget --toggle` works without a tray icon if Crossfeed is running in the same session and `XDG_RUNTIME_DIR` is set. The launcher connects to the private `crossfeed-panel.sock` there; it does not start another console. Esc or **Close** also dismisses the window.

- **Hyprland and Sway:** A layer-shell build can place the window at a corner (default: bottom-right). Set `CROSSFEED_WIDGET_CORNER=top-right`, `bottom-left` or `top-left` in the tray's environment to choose another corner. The helper also accepts `--corner`, `--width` and `--height` (default 330 × 640 logical pixels) when run directly with a signed panel URL on stdin.
- **Plasma:** Wayland uses corner placement when the compositor supports layer-shell. Use the tray menu if clicking the icon opens the menu rather than toggling the window.
- **GNOME Wayland and X11:** A regular compact window opens where the window manager places it. GNOME needs an AppIndicator extension for a tray icon; X11 needs a StatusNotifierItem host, not a legacy XEmbed-only tray. The launcher does not need either.
- Corner placement is not attachment to the icon or a guarantee about which monitor or window gets focus. Use Esc, the same toggle, or Close rather than relying on an outside click.

Merge [the Waybar example](../menubar/linux-widget/waybar-example.jsonc) into the bar config and add `custom/crossfeed` to a modules list. Its click command is:

```jsonc
"custom/crossfeed": {
  "format": "Crossfeed",
  "tooltip": false,
  "on-click": "crossfeed-panel-widget --toggle"
}
```

The same command works in a Hyprland bind (`bind = SUPER, C, exec, crossfeed-panel-widget --toggle`) or a Sway bind (`bindsym $mod+c exec crossfeed-panel-widget --toggle`).

The tray starts a loopback console and passes the signed URL to the sandboxed WebKit helper on stdin. The native panel keeps sign-in data in an in-memory browser session. **Open console** opens the full console in a browser; external HTTP(S) links such as Billing or Status also open outside the widget. If the helper is missing or cannot start, the tray opens a Chromium/Chrome app window, or uses `xdg-open`. Browser windows are not managed by the tray and cannot be toggled closed. Signed browser launches pass the URL to the browser or desktop opener as an argument.

The tray menu has one line per provider with the tightest window, then:

| Item | Does |
|---|---|
| Open panel | Toggles the widget on the tab selected in Settings > General > Open on, or opens the browser fallback |
| Usage and cost | Opens the signed usage page in a browser |
| Settings | Opens signed console settings in a browser |
| Refresh now | Reads every provider that is due, then redraws the title |
| Quit | Stops the tray, its widget and its console |

The tray reads the cached glance and `panel.json` every minute, so a change made in the panel's
Settings reaches the title within a minute, and asks `fleetctl.py glance` to read the sources every
`refresh.every_minutes` minutes (0 is off). AppIndicator hosts differ in what they draw: some show
only the icon and ignore the title text; a logo is a 44 px PNG embedded from `menubar/icons`
(`make-icons.sh` rasterises the panel's SVG logos). Crossfeed Chat wears its own colour mark, in a light and a
dark drawing; the tray takes the dark one on a dark bar (`CROSSFEED_TRAY_THEME=light|dark` overrides the guess).

**The panel** is the console's own page, so it needs nothing extra: `fleetctl.py console` prints a
sign-in link, and `/panel` (or the link with `next=/panel`) draws the tiles. It is 310 px wide and
fine on a phone, follows the operator's Appearance choice (System follows `prefers-color-scheme`),
loads no font or script from anywhere but the console itself, and writes every choice as it is made
to `~/.config/orchestrator/panel.json`, the same file the Mac app reads. `fleetctl.py panel get`
prints that file with defaults filled; `fleetctl.py panel set --json '<doc>'` validates and writes it.

The header's theme switch (the Castor toggle, beside refresh and Settings) cycles System, Light, Dark and
shows the current choice; it writes the same `appearance` value as Settings > General > Appearance.
Limit resets the account holds show as `🎟️ n held` on their window, and the Overview alert line says
`Claude 96% · 🎟️ 1 held` with a Use button instead of a run-out.

Settings > General > When a limit runs out is Notify (the default), Quiet or Auto (`limit_policy`).
Notify announces each used-up window once per natural reset, naming what can help: `🎟️ 1 reset` (Use
opens the reset's own confirmation on its tab, and never spends it) and `🪙 11,872 credits` (opens the
provider's tab). Quiet announces nothing; the panel and the title still show every limit. Auto spends one
held reset by itself when a limit is used up and its own reset is more than `min_hours` away (1 to 168,
12 by default, a stepper under the chips), and otherwise behaves as Notify; it is never on unless the
operator turns it on. The tray shows the notifications through the freedesktop notification service
(D-Bus `org.freedesktop.Notifications`) when the desktop has one, and shows none without it.

**More.** Every tab is Shown, In More or Off (Settings > Tabs). The strip ends with one More tab (⋯):
it opens a compact list of the tabs in More (logo, name, tightest window), the pools no tab names
(the old Other tab) and, last, Add provider, which opens the console's Add provider form. Drag a tab onto
More to tuck it away, or a row out of the list onto the strip to bring it back. By default Copilot,
OpenRouter, Gemini API and Crossfeed Chat are in More. Overview draws a card only for the Shown tabs, so what is In More stays out of the first view. Add provider is also the last tile on Overview;
`/login?key=…&next=/#provider-setup` signs in and lands on the form, open.

What `panel.json` holds, besides the tabs and tiles: `appearance` (`system`, `light`, `dark`),
`limit_policy` (`mode`: `notify`, `quiet`, `auto`; `min_hours`: 1 to 168; the older `auto_use_resets: when_used_up`
reads as Auto and is dropped on the next write), `more_tabs` (the tab ids In More, in order; `hidden_tabs` are Off),
`menubar` (`icon`: `crossfeed`, `provider`, `none`; `text`, `show`, `window`, `count`, `extra`, `reset`),
`refresh` (`on_open`: read again when the page opens and its data is older than a minute;
`every_minutes`: 0, 1, 5 or 15), `open_on` (`last` or a tab id) with `last_tab`, `budgets` (a monthly
USD figure per API pool, typed: more than 0, at most 100,000, two decimals at most; shown against spend
and never enforced) and `tile_options` (a graph's `metric` and `days`).

**API pools** (OpenRouter, Gemini API, and any pool billed per token or by prepaid credit) are tabs of
their own with Spend, Balance, Models, Activity, Status and Links tiles. Crossfeed Chat is not one: it
drives your ChatGPT subscription, so its tab shows run counts and the models it runs (GPT-6 Pro first),
never money or a budget. Their figures come from the OpenRouter reader's saved account reading, from an OpenAI or
Anthropic organisation cost report when an admin key is stored (`fleetctl.py secret set openai-admin`
or `anthropic-admin`, and `"api_usage": {"source": "admin-cost-api", "provider": "openai"}` in the
pool's overlay block), or from Crossfeed's own runs, which the tab labels "Measured by Crossfeed".
They are read with the quota sources, cached in `<state>/api-usage.json`, and never while a page renders.

Tiles can come from plugins: see [PLUGINS.md](PLUGINS.md).

## Linux coverage

In `menubar/`, run `go vet ./...`, `CGO_ENABLED=0 go test ./...`, and the session-bus contract against a fixture tray host:

```bash
dbus-run-session -- env CROSSFEED_DBUS_CONTRACT=1 CGO_ENABLED=0 go test -count=1 -run '^TestTrayDBus$' -v
```

The headless browser flows (`tests/panel-flows.cjs`, set `PANEL_BROWSER=webkit` for Playwright WebKit) use the real console with fixed data. They check the shared cards and compact layout, not the native GTK window. A desktop session is needed to verify real tray-host behavior, native placement, monitor choice and keyboard focus.

## The daily market refresh

`scripts/market-refresh.py` fetches public model data (prices, context sizes, benchmark priors) that routing uses as a prior. Run it once a day with the examples in `examples/linux/`:

- **systemd:** copy `crossfeed-market-refresh.service` and `.timer` to `~/.config/systemd/user/`, point `ExecStart` at your clone, then `systemctl --user daemon-reload && systemctl --user enable --now crossfeed-market-refresh.timer`.
- **cron:** add the line in `market-refresh.cron` with `crontab -e`.

The refresh also reads each installed tool's model list: `opencode models --standalone`, `agy models` and the Codex CLI's own cache (`~/.codex/models_cache.json`, or `$CODEX_HOME`; `CODEX_MODELS_CACHE` overrides the path). A model that Codex lists (`visibility: list`) and the roster does not yet route enters the candidate-only `codex-catalog` pool, unverified and with no roles; admit it as a Codex model card to route it. A cache older than 14 days counts as unknown and retires nothing. Give the scheduler a `PATH` that reaches these CLIs: a check that stays unknown on two runs in a row (for example "opencode not found on PATH") becomes the report's first line and the job exits non-zero. The consecutive count lives in `market/catalog-unknown-streak.json` under the state directory.

## Running the tests

```bash
bash tests/run-all.sh
```

The runner discovers every suite, prints its verdict and ends with `ALL N SUITES GREEN`, or names failed suites and shows the tail of their output. Runtime depends on the platform.
