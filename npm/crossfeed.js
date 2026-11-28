#!/usr/bin/env node
// The `crossfeed` command from npm. Crossfeed itself is Python (standard library only); this file
// finds a Python 3.9 or newer and hands every argument to scripts/crossfeed_cli.py.
"use strict";

const { spawnSync } = require("node:child_process");
const path = require("node:path");

const ROOT = path.resolve(__dirname, "..");
const CLI = path.join(ROOT, "scripts", "crossfeed_cli.py");
const MINIMUM = [3, 9];

function version(python) {
  const probe = spawnSync(python, ["-c", "import sys; print('%d.%d' % sys.version_info[:2])"], {
    encoding: "utf8",
    stdio: ["ignore", "pipe", "ignore"],
  });
  if (probe.error || probe.status !== 0) return null;
  const [major, minor] = probe.stdout.trim().split(".").map(Number);
  return Number.isInteger(major) && Number.isInteger(minor) ? [major, minor] : null;
}

function findPython() {
  const tried = [];
  const candidates = [process.env.CROSSFEED_PYTHON, "python3", "python"].filter(Boolean);
  for (const python of candidates) {
    const found = version(python);
    if (!found) continue;
    tried.push(`${python} ${found.join(".")}`);
    if (found[0] > MINIMUM[0] || (found[0] === MINIMUM[0] && found[1] >= MINIMUM[1])) return { python, tried };
  }
  return { python: null, tried };
}

function main() {
  const { python, tried } = findPython();
  if (!python) {
    const seen = tried.length ? ` Found: ${tried.join(", ")}.` : " No python3 was found on PATH.";
    const hint =
      process.platform === "darwin"
        ? "On macOS, run `xcode-select --install` or install Python from https://www.python.org/downloads/."
        : "On Debian or Ubuntu: sudo apt install python3 jq";
    process.stderr.write(`crossfeed needs Python ${MINIMUM.join(".")} or newer.${seen}\n${hint}\n` +
      "Set CROSSFEED_PYTHON to a specific interpreter if it is not on PATH.\n");
    return 127;
  }
  const run = spawnSync(python, [CLI, ...process.argv.slice(2)], {
    stdio: "inherit",
    env: { ...process.env, CROSSFEED_PYTHON: python, CROSSFEED_LAUNCHER: "npm" },
  });
  if (run.error) {
    process.stderr.write(`crossfeed: could not start ${python}: ${run.error.message}\n`);
    return 127;
  }
  if (run.signal) {
    process.kill(process.pid, run.signal);
    return 1;
  }
  return run.status === null ? 1 : run.status;
}

process.exitCode = main();
