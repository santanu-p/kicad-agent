# Security

- **Sandbox:** set `KICAD_MCP_ROOT` to confine all tool file access
  to one directory tree. Paths are resolved (symlinks included)
  and traversal outside the root is rejected.
- **HTTP transport** (`serve --http`) binds **127.0.0.1 only** and
  has **no authentication**. Tools can write files — never expose
  it beyond localhost or port-forward it.
- **No network, no telemetry.** The server makes no outbound
  connections. Subprocesses (kicad-cli, Freerouting, ngspice) are
  launched with argument arrays, never through a shell.
- **Writes** are atomic (temp file + replace) with timestamped
  `.bak` backups; mutating tools are annotated so MCP clients can
  require approval; live IPC save is confirm-gated.
- **Reporting:** until the public repo exists, report issues to the
  maintainer through the channel where you obtained the package.
  Do not include credentials or private design files in reports.
