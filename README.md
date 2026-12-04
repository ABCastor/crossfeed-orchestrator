<h1><img src="docs/readme-header.svg" width="112" height="72" align="absmiddle" alt=""> <img src="docs/crossfeed-orchestrator-title.svg" width="354" align="absmiddle" alt="Crossfeed Orchestrator*"></h1>

Crossfeed Orchestrator shows how much is left on each AI coding plan you pay for and sends every agent job to a plan that has room.

It runs each vendor's own command-line tool (Claude Code, Codex, Antigravity, OpenCode, GitHub Copilot), signed in the way the vendor intends, so there are no new keys to hand over. It runs on macOS and Linux.

[![Checks](https://github.com/ABCastor/crossfeed-orchestrator/actions/workflows/checks.yml/badge.svg?branch=main)](https://github.com/ABCastor/crossfeed-orchestrator/actions/workflows/checks.yml)

<p><img src="docs/menu.png" width="310" alt="The Crossfeed menu: Claude 96% used with a 40% deficit against its weekly pace, Codex used up until Sunday, Copilot 0% used, Antigravity 93% used on its Gemini weekly window, OpenCode 48% used, and two metered APIs with this month's spend. The header warns that Gemini runs out in 1 hour 52 minutes."></p>

## What it does

When one plan is nearly used up, the next job goes to a plan that still has room, and Crossfeed says why. Here Codex had spent its weekly allowance, so an implementation job went to Antigravity:

```console
$ crossfeed select --role implementation
… scripts/agy-agent.sh --lane antigravity-gemini-4-argon-high --model gemini-4-argon-high --role implementation --write --sandbox --effort high --prompt '<task>'
antigravity-argon/gemini-4-argon/high: 0.100000 | cash included, estimated $0, worst case $0
Pool prices: {"antigravity-argon": 1.0, "antigravity-gemini": 1.0, "codex": 2.07}
skipped codex: pool exhausted or switched off (3 routes)
```

Every pick weighs three things: how likely each model is to get that kind of job right (public benchmark results such as [Terminal-Bench](https://www.tbench.ai) to start, then the results you accept), how fast each plan is burning toward its reset, and what the job costs in money, which is zero on a plan you already pay for. The pool *price* above is the burn: 0 for a plan with room to spare, rising as a plan heads past 90% of its window before it resets. A plan whose reading failed is priced at 1.0, so it is used with care rather than as if it were free. `select --json` lists the three best options and every rejected one with its reason.

`crossfeed dispatch` then runs the pick under a watchdog and writes a receipt: the model you asked for, the model it chose, and the model the vendor reported, or "unconfirmed" when the CLI does not say. A plan with no reading shows as unknown and routes at full quality. Crossfeed never invents a percentage.

## Install

You need [Node.js](https://nodejs.org) 18 or newer for `npx`, Python 3.9 or newer, bash and [jq](https://jqlang.org), plus at least one of the CLIs above, installed and signed in.

```bash
npx -y @abcastor/crossfeed setup
crossfeed doctor
```

`setup` does four things and prints each one:

- copies Crossfeed to `~/.local/share/crossfeed` and puts a `crossfeed` command in `~/.local/bin`;
- links the agent skill into Claude Code (`~/.claude/skills`), Codex and other agents (`~/.agents/skills`) and Pi, for the ones it finds;
- runs `crossfeed init`, which looks for each CLI on your PATH and for its own sign-in file or Keychain item, without reading it, and writes your *overlay* (`~/.config/orchestrator/access-overlay.json`) with only the plans that are installed and signed in;
- runs `crossfeed doctor`, which lists what to fix (a missing CLI, a plan reading that failed, missing model settings) apart from what is only worth knowing.

A CLI that is installed but signed out is left out, with the command that signs it in. Sign in, then run `crossfeed init --force`; the old overlay is kept as a dated backup. On Debian or Ubuntu, `sudo apt install python3 jq procps` covers the rest.

From a clone instead of npm:

```bash
git clone https://github.com/ABCastor/crossfeed-orchestrator
cd crossfeed-orchestrator
python3 scripts/crossfeed_cli.py setup --link
```

`--link` points the install at the clone, so a `git pull` updates it.

## Use it

```bash
crossfeed brief                              # each plan's tightest window, reset and price
crossfeed select --role review --json        # what would run, and why
crossfeed dispatch --role review --mode read-only --dir "$PWD" \
  --prompt "Review the retry paths and report concrete defects." --last /tmp/review.txt
crossfeed console                            # the local console; --no-open prints its link
```

Agents use the same commands through the skill. A first prompt to try in Claude Code or Codex: "Use the Crossfeed Orchestrator skill. Show which model and thinking level you would use for code review and why. Do not run a model."

Each plan has a spend level, and every model has a switch. Agents read both before choosing:

| Level | What the router does |
|---|---|
| `off` | never uses the plan |
| `low` | cheapest capable model first, one call at a time |
| `normal` | spends by the quota bands (the default) |
| `high` | strong models freely until the plan is critical |
| `priority` | tries this plan first when it fits the job, chooses the model normally, and follows quota like High |
| `forced` (Max) | tries this plan first when it fits, always uses its smartest model and ignores quota estimates, but not provider refusals |

```bash
crossfeed level codex low
crossfeed model-toggle claude claude-opus-5-5 off
```

## The menu bar, the tray and the panel

```bash
crossfeed menubar
```

On macOS this installs the menu bar app from the latest [GitHub release](https://github.com/ABCastor/crossfeed-orchestrator/releases) after checking that Apple notarised it. On Linux it installs the tray after checking the release's SHA-256 sums. While no release carries a build, it prints the steps to build one from source (Swift on macOS, Go on Linux). On a phone the dashboard opens **Overview**: the menu bar's plans, quota gauges and provider tabs, with the dashboard sections along the bottom. Tap a provider for its readings and model list, or **More** for the other providers. A model's Copy button copies its ID. Overview uses the same tile order, hidden tiles and Used/Left preference as the menu. Desktop users can select Overview in the header or open `/overview` directly. The standalone tray panel (`/panel`) and read-only readings (`/phone`) remain available. [Menu bar and tray details](docs/CROSSFEED-TRAY.md).

[Open the full dashboard on your phone](docs/REMOTE-CONSOLE.md) over your own private Tailscale network, or use Cloudflare Access if you prefer a browser-only login.

## Limits

- **Windows is not supported.** Linux runs the core and the tests; the tray has not been run in a real desktop panel. See [Linux](docs/LINUX.md).
- **It reads only what vendors expose.** Claude, Codex, Antigravity and Copilot readings come from each tool's own sign-in; OpenCode Go needs its key; others need a [quota source](docs/QUOTA-REFRESH.md) you configure.
- **Some tools have fixed shapes.** Antigravity has no read-only mode, so it takes write jobs only. Copilot runs read-only on its Auto model.
- **The Claude lane depends on Anthropic.** It runs `claude -p` on your subscription sign-in. Anthropic's terms describe "ordinary, individual usage"; Crossfeed does not claim any vendor approved this use.
- **It is not a gateway.** It does not proxy API calls or re-expose a subscription login to other apps. For that, look at [LiteLLM](https://github.com/BerriAI/litellm) or [claude-code-router](https://github.com/musistudio/claude-code-router).
- **Nobody else has run it yet.** The router is tested on synthetic data and one operator's plans, not on yours.

## Tests

```bash
bash tests/run-all.sh
```

The suite uses fake CLIs and synthetic data, on Linux and macOS in CI. It does not prove live provider access or that a worker's answer is right.

## Documentation

[Optional decision models](docs/DECISIONS.md): short typed judgments with a separate hosted-model roster and spend ledger. No local models or always-on server.

- [Usage guide](docs/USAGE.md): routing, wrappers, parallel jobs, providers and quota sources.
- [Selector](docs/SELECTOR.md), [thinking levels](docs/EFFORT.md) and [adapter contracts](docs/ADAPTERS.md).
- [Agent skill](skill/SKILL.md) and [skill installation](docs/SKILL-INSTALL.md).
- [Plugins](docs/PLUGINS.md): add your own tile to the menu.
- [API client setup](docs/LANES-API.md) and the optional [ChatGPT relay](docs/CHATGPT.md), which needs a separate service and carries account risk.

## Credit

The macOS menu is adapted from [CodexBar](https://github.com/steipete/CodexBar) v0.67.0 by Peter Steinberger (MIT), and parts of the Codex, Claude and Antigravity usage readers follow its field handling. [NOTICE](NOTICE) lists each adapted file. Provider logos come from [Lobe Icons](https://github.com/lobehub/lobe-icons) (MIT).

Credit to upstream contributor: Rocco Angelella's [PiLink](https://github.com/roccoangelella/PiLink) introduced the ChatGPT gateway approach that the optional relay implements separately.

## Licence

The code is [Apache 2.0](LICENSE). The artwork and bundled fonts have separate terms in [NOTICE](NOTICE).

<p><a href="https://abcastor.com"><img src="docs/castor-footer.svg" width="350" alt="Chip, the Castor beaver, Castor, we give a dam"></a></p>

<p><a href="https://emanuelegrusso.com"><img src="docs/credit/by-ema.svg" alt="By Emanuele Russo"></a></p>
