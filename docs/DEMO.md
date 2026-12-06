# Console demo and screenshots

The demo runs the real console with fictional, separately billed subscriptions, including two distinct demo ChatGPT accounts, prices and quota observations. Its overlay and runtime live in a temporary directory, quota refresh is disabled, model pins are removed, and the direct Codex default is fixed for the demo instead of reading your CLI configuration. Three fictional ChatGPT labels, five saved chats and 48 fictional completed requests show the local Pro estimate and its fallback order; their key paths stay inside the temporary directory. It starts no workers and reads no gateway key. Closing the demo process removes its temporary state.

```bash
python3 examples/console-demo.py
```

The console opens in your default browser, signed in. The command prints its URL, keeping the one-use login key out of terminal output. Stop the demo with Ctrl-C. Normal use is `python3 scripts/fleetctl.py console` against your own configuration.

To make the README screenshots, install [Playwright for Python](https://playwright.dev/python/) (`pip install playwright && playwright install chromium`) and run:

```bash
python3 examples/console-demo.py --shots docs
```

It saves `console-dark.png`, `console-light.png` and `console-model-switch.png` (the dark overview, the light overview and the ChatGPT model-switch close-up) in a headless browser, then stops. Apply lossless PNG compression before committing; keep the captured pixels intact.
