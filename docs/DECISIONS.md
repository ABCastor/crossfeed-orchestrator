# Optional hosted decisions

A decision model picks a label, gives a numeric judgment, or extracts named values. It cannot run tools. The module is not part of the core npm package, does not install model weights, and never starts a background service.

From a source checkout, install only if wanted: `python3 -m pip install ./modules/decide` in a virtual environment and point `CROSSFEED_PYTHON` to that environment's Python for the npm launcher. For a checkout-only trial use `PYTHONPATH=modules/decide python3 scripts/crossfeed_cli.py decide --roster`. No keys are required for the roster. `crossfeed decide --usage` shows the last 100 local receipts. To remove the module uninstall `crossfeed-decisions` from that interpreter; accounting remains.

## Enable one lane

Merge this section into the operator's canonical mode-0600 `~/.config/orchestrator/access-overlay.json`; do not replace the rest of the overlay. Set the Extra Usage confirmation **only after checking the Console setting**. No decision lane ships enabled. Language model (chat) workers and their selector are separate.

```json
{"decisions":{"go_extra_usage_off":true,"go_percent":10,"go_monthly_decision_usd":10,
  "lanes":{"go:gemini-decision-1":{"enabled":true,"data_policy":"public-only"}}}}
```

Go uses the injected `OPENCODE_API_KEY`; free OpenRouter uses `OPENROUTER_API_KEY`. A key by itself is not funding authority. Omitted material class defaults to private. Only Go may explicitly increase its material ceiling to `code-ok` or `private-ok`.

Run `crossfeed decide --request FILE` (or `--request -` for JSON on stdin). Example request:

```json
{"task":"done","kind":"choice","state":{"crit":"pytest exits 0","report":"84 passed, exit 0"},
 "instructions":"Does the supplied evidence meet the criterion?","criteria":{"PASS":"met","FAIL":"not met"},"data_class":"public"}
```

One JSON object comes back with the answer, lane, local receipt ID, reported cash USD and latency. Errors exit nonzero, not an affirmative answer. `scripts/decide.py done` uses its measured instructions on an eligible enabled lane. Explicit worker overrides keep their worker path.

- **choice:** string-to-description map; returns one label.
- **score:** ordered description array; returns an expected index from zero to the last level.
- **bool:** criteria keys `true` and `false`; returns a probability of true, not a thresholded boolean.
- **extract:** instead of criteria, supply e.g. `"fields":{"amount":{"type":"number"},"date":{"type":"date"}}`. Returns the named values or nulls. Text, number and date fields supported. State is an object of named plain-text strings (no nested provider content parts), no URLs fetched, attachments, images or web grounding.

## Select by evidence, not by catalogue

See [labelled results](DECISION-EVIDENCE.md). Only Gemini is admitted for `done:choice`; all three Go models matched best-of-three code selection. Keep-going remains on chat: none matched both the hard and held-out floors. Do not use best-of evidence to enable a general LLM judge. Catalogue-only lanes (including Clef, Microsoft, Decider, Clairic) stay unavailable until their **own task and version** has evidence.

To record a separately measured task, add a `decisions.evidence` entry of the form `{"your-task:score":{"go:jev-1.14":[[correct,total,required_correct]]}}` using actual integer counts on the same labelled cases as the baseline. Supply every required slice, including held-out tests. All slices must meet their floors. This file is owner-controlled; callers cannot upload evidence or prices in a request. Within qualified lanes insertion order is the preference order. Exact `lane` requests never waive evidence or funding.

## Money and data

- **Go** reserves the whole supported model context at its upper list price before sending, compares list USD to the plan's decision-only monthly USD limit, and also records the **separate** provider-reported normalized allowance. In this experiment a zero cash charge consumed six times list USD in allowance units. The conservative trailing 31-day cap cannot reset earlier than a billing month. Set the actual decision-only plan limit when not on base Go. The default share is 10%; change it in the operator configuration. An unknown charge retains its reservation; an unexpected cash charge or overrun blocks the route until reconciled.
- **Free OpenRouter** only admits explicitly public material on the two exact Decider `:free` IDs, with a live zero quote and the upstream host pinned. Unexpected charges use Crossfeed's existing freeze record. No retry.
- **Paid OpenRouter and TypeSafe** require a named lane on the request. In addition to enabled lane and task evidence, configure the lane's `account` (the same funding account and initialized cash ledger used by other Crossfeed transports), `key_ref` (1Password), `provider` (exact OpenRouter host), `tariff` (Crossfeed's unexpired input/output USD per million, context/output tokens and input-byte upper bounds, source and timestamps), and `approved_prompt_sha256` for the *entire outgoing JSON body*. Bytes are canonical UTF-8 JSON with sorted keys, compact separators and no ASCII escaping; on OpenRouter they include the provider pin and price maxima. Only approved public bytes; no paid permission is inferred from this guide. A missing provider-reported final cost (possible on TypeSafe) is **not zero**: no answer is released, retain the shared hold for reconciliation. The local ledger is not the provider's bill.

The full decision ledger is `~/.local/state/orchestrator/decisions.sqlite3`, resolved from the OS account rather than worker HOME. No request or answer text is logged. Holds survive process crashes. Unknown/blocked receipts require operator review; do not delete the ledger to reset headroom.

## MCP without a daemon

Configure a client **only if wanted** with command `crossfeed`, args `["decide","--mcp"]`. The client launches it on demand, exchanges newline-delimited JSON-RPC on stdin/stdout, and closes stdin to stop it. Tool `decide` takes the same object and applies the same checks as the CLI. There is no listening port or auto-registration.
