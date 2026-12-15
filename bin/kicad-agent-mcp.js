#!/usr/bin/env node
/**
 * kicad-agent MCP server launcher (npx entry point).
 * The server itself is zero-dependency Python; this wrapper finds a
 * Python 3.10+ interpreter and execs it with the bundled sources.
 * Usage: npx kicad-agent-mcp [serve|detect|list-tools|call ...]
 */
"use strict";
const { spawn } = require("child_process");
const path = require("path");
const fs = require("fs");

const root = path.resolve(__dirname, "..");
const src = path.join(root, "src");
if (!fs.existsSync(path.join(src, "kicad_agent_mcp"))) {
  console.error("kicad-agent: bundled Python sources not found at " + src);
  process.exit(1);
}

const candidates = process.env.KICAD_AGENT_PYTHON
  ? [process.env.KICAD_AGENT_PYTHON]
  : process.platform === "win32"
    ? ["python", "python3", "py"]
    : ["python3", "python"];

function tryLaunch(index) {
  if (index >= candidates.length) {
    console.error(
      "kicad-agent: Python 3.10+ not found. Install Python from " +
      "https://www.python.org/downloads/ or set KICAD_AGENT_PYTHON " +
      "to your interpreter path."
    );
    process.exit(1);
  }
  const env = Object.assign({}, process.env, {
    PYTHONPATH: src + (process.env.PYTHONPATH ? path.delimiter + process.env.PYTHONPATH : ""),
  });
  const args = ["-m", "kicad_agent_mcp"].concat(process.argv.slice(2));
  if (!process.argv[2]) args.push("serve");
  const child = spawn(candidates[index], args, { stdio: "inherit", env });
  child.on("error", (err) => {
    if (err.code === "ENOENT") tryLaunch(index + 1);
    else { console.error("kicad-agent:", err.message); process.exit(1); }
  });
  child.on("exit", (code, signal) => {
    if (signal) process.kill(process.pid, signal);
    else process.exit(code === null ? 1 : code);
  });
  for (const sig of ["SIGINT", "SIGTERM"]) {
    process.on(sig, () => child.kill(sig));
  }
}
tryLaunch(0);
