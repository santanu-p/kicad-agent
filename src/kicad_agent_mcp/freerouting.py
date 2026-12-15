"""Freerouting autorouter integration.

Discovery order:
  1. $FREEROUTING_BIN          (native freerouting-cli binary)
  2. $FREEROUTING_JAR + java   (classic jar)
  3. freerouting-cli / freerouting on PATH
  4. freerouting*.jar in common locations + java
  5. docker/podman image ghcr.io/freerouting/freerouting

Pipeline: .kicad_pcb --(specctra.export_dsn)--> .dsn --(Freerouting)-->
.ses --(specctra.import_ses)--> routed .kicad_pcb, then review. When
Freerouting is absent the DSN is still exported and the result says
exactly how to install/run it — prepared work, honest status.
"""
from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess
from pathlib import Path

from . import kicad_files as kf, review, specctra

DOCKER_IMAGE = "ghcr.io/freerouting/freerouting:latest"
DOWNLOAD_URL = "https://github.com/freerouting/freerouting/releases/latest"


def _java() -> str | None:
    env = os.environ.get("JAVA_HOME", "")
    if env:
        cand = Path(env) / "bin" / "java"
        if cand.exists():
            return str(cand)
    return shutil.which("java")


def detect() -> dict:
    env_bin = os.environ.get("FREEROUTING_BIN", "").strip()
    env_jar = os.environ.get("FREEROUTING_JAR", "").strip()
    java = _java()
    if env_bin and Path(env_bin).exists():
        return {"available": True, "kind": "binary", "path": env_bin, "java": java}
    if env_jar and Path(env_jar).exists() and java:
        return {"available": True, "kind": "jar", "path": env_jar, "java": java}
    for name in ("freerouting-cli", "freerouting"):
        found = shutil.which(name)
        if found:
            return {"available": True, "kind": "binary", "path": found, "java": java}
    if java:
        for pattern in (str(Path.home() / "freerouting*.jar"),
                        "/opt/freerouting/freerouting*.jar",
                        "/usr/share/freerouting/freerouting*.jar",
                        "/usr/local/share/freerouting/freerouting*.jar"):
            hits = sorted(glob.glob(pattern), reverse=True)
            if hits:
                return {"available": True, "kind": "jar", "path": hits[0], "java": java}
    for runtime in ("docker", "podman"):
        if shutil.which(runtime):
            return {"available": True, "kind": runtime, "path": DOCKER_IMAGE,
                    "java": java,
                    "note": f"will run {DOCKER_IMAGE} via {runtime} (image pulled on first use)"}
    return {
        "available": False, "kind": None, "path": None, "java": java,
        "install": [
            f"Download freerouting-cli for your OS from {DOWNLOAD_URL} and put it on PATH "
            "(no Java needed), or set FREEROUTING_BIN=/path/to/freerouting-cli",
            "Or download freerouting-<version>.jar + a JRE 21+ and set FREEROUTING_JAR",
            f"Or install Docker/Podman; the {DOCKER_IMAGE} image is used automatically",
        ],
    }


def build_command(info: dict, dsn: Path, ses: Path, *, max_passes: int = 100,
                  threads: int = 0, optimizer: bool = True,
                  ignore_net_classes: list[str] | None = None,
                  legacy_flags: bool = False) -> list[str]:
    router_args: list[str] = []
    if legacy_flags:
        router_args += ["-mp", str(max_passes)]
        if threads:
            router_args += ["-mt", str(threads)]
    else:
        router_args += [f"--router.autorouter.max_passes={max_passes}",
                        f"--router.optimizer.enabled={'true' if optimizer else 'false'}"]
        if threads:
            router_args.append(f"--router.max_threads={threads}")
        if ignore_net_classes:
            router_args.append("--router.autorouter.ignore_net_classes="
                               + ",".join(ignore_net_classes))
    if info["kind"] == "binary":
        return [info["path"], "-de", str(dsn), "-do", str(ses), *router_args]
    if info["kind"] == "jar":
        return [info["java"], "-Djava.awt.headless=true", "-jar", info["path"],
                "-de", str(dsn), "-do", str(ses), *router_args]
    if info["kind"] in ("docker", "podman"):
        workdir = dsn.parent
        return [info["kind"], "run", "--rm", "-v", f"{workdir}:/work",
                info["path"], "-de", f"/work/{dsn.name}", "-do", f"/work/{ses.name}",
                *router_args]
    raise RuntimeError("Freerouting not available")


def _parse_log(text: str) -> dict:
    stats: dict = {}
    unrouted = re.findall(r"\((\d+) unrouted and (\d+) violations\)", text)
    if unrouted:
        stats["unrouted"] = int(unrouted[-1][0])
        stats["violations"] = int(unrouted[-1][1])
    score = re.findall(r"final score: ([\d.]+)", text)
    if score:
        stats["final_score"] = float(score[-1])
    incomplete = re.findall(r"incomplete connections: (\d+)", text)
    if incomplete:
        stats["incomplete_connections"] = int(incomplete[-1])
    return stats


def run_freerouting(dsn: Path, ses: Path, *, max_passes: int = 100,
                    threads: int = 0, optimizer: bool = True,
                    ignore_net_classes: list[str] | None = None,
                    timeout: int = 900) -> dict:
    info = detect()
    if not info["available"]:
        return {"ok": False, "available": False, "error": "Freerouting not found",
                "install": info["install"], "dsn": str(dsn),
                "manual_command": f"freerouting-cli -de {dsn} -do {ses}"}
    ses.parent.mkdir(parents=True, exist_ok=True)
    if ses.exists():
        ses.unlink()  # never import a stale SES from a previous run
    attempts = []
    for legacy in (False, True):
        cmd = build_command(info, dsn, ses, max_passes=max_passes, threads=threads,
                            optimizer=optimizer,
                            ignore_net_classes=ignore_net_classes,
                            legacy_flags=legacy)
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return {"ok": False, "available": True, "kind": info["kind"],
                    "error": f"Freerouting timed out after {timeout}s",
                    "command": cmd, "dsn": str(dsn)}
        log = (proc.stdout or "") + (proc.stderr or "")
        attempts.append({"command": cmd, "exit_code": proc.returncode,
                         "legacy_flags": legacy})
        if proc.returncode == 0 and ses.exists() and ses.stat().st_size > 0:
            return {"ok": True, "available": True, "kind": info["kind"],
                    "path": info["path"], "command": cmd,
                    "exit_code": proc.returncode, "ses": str(ses),
                    "stats": _parse_log(log), "log_tail": log[-3000:],
                    "attempts": attempts}
        # Modern flags rejected by an old build? Retry once with legacy.
        if legacy or not re.search(r"unknown|unrecognized|invalid.*(argument|option|parameter)",
                                   log, re.I):
            break
    return {"ok": False, "available": True, "kind": info["kind"],
            "error": "Freerouting ran but produced no SES file",
            "attempts": attempts, "dsn": str(dsn), "log_tail": log[-3000:]}


def route_board(pcb_path: Path, *, max_passes: int = 100, threads: int = 0,
                optimizer: bool = True, track_width_mm: float = 0.25,
                clearance_mm: float = 0.2, ignore_nets: list[str] | None = None,
                replace_existing: bool = True, timeout: int = 900,
                work_dir: Path | None = None) -> dict:
    """Full pipeline: DSN export -> Freerouting -> SES import -> review."""
    work = work_dir or pcb_path.parent
    work.mkdir(parents=True, exist_ok=True)
    dsn_path = work / (pcb_path.stem + ".dsn")
    ses_path = work / (pcb_path.stem + ".ses")
    dsn_text, dsn_report = specctra.export_dsn(
        pcb_path, track_width_mm=track_width_mm, clearance_mm=clearance_mm,
        ignore_nets=ignore_nets,
        include_existing_wiring=not replace_existing)
    dsn_path.write_text(dsn_text)
    result: dict = {"pcb": str(pcb_path), "dsn": str(dsn_path),
                    "dsn_report": dsn_report}
    run = run_freerouting(dsn_path, ses_path, max_passes=max_passes,
                          threads=threads, optimizer=optimizer, timeout=timeout)
    result["freerouting"] = run
    if not run.get("ok"):
        result["ok"] = False
        result["stage"] = "freerouting"
        result["next_step"] = ("Install Freerouting (see freerouting.install), then "
                               "re-run route_autorouter — or route the exported DSN "
                               "manually and import_ses the result.")
        return result
    imported = specctra.import_ses(pcb_path, ses_path.read_text(),
                                   replace_existing=replace_existing)
    result["import"] = imported
    result["ses"] = str(ses_path)
    sch = pcb_path.with_suffix(".kicad_sch")
    result["design_review"] = review.design_review(
        sch if sch.exists() else None, pcb_path)
    result["ok"] = True
    stats = run.get("stats", {})
    result["fully_routed"] = stats.get("unrouted", None) == 0
    return result
