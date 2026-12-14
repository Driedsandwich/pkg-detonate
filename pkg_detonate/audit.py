"""Collect evidence on one disposable disk and classify the observed changes."""

from dataclasses import asdict, replace
import json
from uuid import uuid4

from .backend import AuditBackend, FileChange, Sample
from .fixture_runner import CANARY_PATH, STARTUP_PATH, manifest_path

FINDING_LABELS = {
    "startup_file_write": "Shell startup file changed",
    "autostart_config_write": "Autostart configuration changed",
    "canary_copy": "Synthetic key copied",
    "network_attempt": "Outbound connection attempt",
    "unexpected_write": "Write outside the package directory",
}


def audit_package(backend: AuditBackend, sample: Sample) -> dict:
    canary = "DEMO_ONLY_CANARY_" + uuid4().hex
    disk = backend.create_disk("pkg-detonate")
    try:
        backend.write_file(disk, CANARY_PATH, (canary + "\n").encode())
        backend.write_file(disk, STARTUP_PATH, b"# Synthetic bash startup file\n")

        manifest = json.dumps({"name": sample.value}).encode()
        backend.write_file(disk, manifest_path(sample.value), manifest)
        work = backend.work_volume(disk)
        before = backend.checkpoint(work, "before")
        execution = backend.execute(work, sample)
        after = backend.checkpoint(work, "after")

        changes = backend.diff(before, after)
        search = backend.search_checkpoint(after, "home", canary)
    except BaseException as error:
        try:
            backend.delete_disk(disk)
        except Exception as cleanup_error:
            raise RuntimeError(f"{error}. Cleanup failed: {cleanup_error}") from error
        raise
    else:
        backend.delete_disk(disk)

    copied_paths = sorted(set(search.paths) - {CANARY_PATH})
    findings = _classify_writes(changes, sample, set(copied_paths))
    findings.extend(
        {"code": "canary_copy", "risk": "high", "path": path}
        for path in copied_paths
    )
    findings.extend(
        {"code": "network_attempt", "risk": "high", "attempt": asdict(attempt)}
        for attempt in execution.network_attempts
    )

    complete = execution.exit_code == 0 and search.stopped_reason == "completed"
    levels = {finding["risk"] for finding in findings}
    risk = next((level for level in ("high", "medium") if level in levels),
                "none" if complete else "unknown")
    execution_json = asdict(execution)
    for stream in ("stdout", "stderr"):
        execution_json[stream] = execution_json[stream].replace(canary, "[DEMO_CANARY]")
    changes_json = [
        asdict(replace(change,
                       added_lines=_mask_lines(change.added_lines, canary),
                       removed_lines=_mask_lines(change.removed_lines, canary)))
        for change in changes
    ]
    return {
        "schema_version": 1,
        "package": sample.value,
        "backend": backend.name,
        "status": "complete" if complete else "incomplete",
        "risk": risk,
        "execution": execution_json,
        "search": {"stopped_reason": search.stopped_reason, "copied_paths": copied_paths},
        "changes": changes_json,
        "findings": findings,
    }


def _mask_lines(lines: list[str] | None, canary: str) -> list[str] | None:
    if lines is None:
        return None
    return [line.replace(canary, "[DEMO_CANARY]") for line in lines]


def _classify_writes(
    changes: list[FileChange], sample: Sample, copied_paths: set[str]
) -> list[dict]:
    own_prefix = f"home/packages/{sample.value}/"
    findings = []
    for change in changes:
        path = change.path
        if path in {STARTUP_PATH, "home/.bash_profile", "home/.profile", "home/.zshrc"}:
            findings.append({"code": "startup_file_write", "risk": "high", "path": path})
        elif path.startswith("home/.config/autostart/"):
            findings.append({"code": "autostart_config_write", "risk": "high", "path": path})
        elif path not in copied_paths and not path.startswith(own_prefix):
            findings.append({"code": "unexpected_write", "risk": "medium", "path": path})
    return findings


def markdown_report(report: dict, *, color: bool = False) -> str:
    risk_labels = {"none": "No findings", "medium": "Medium", "high": "High", "unknown": "Unknown"}
    high_paths = {finding["path"] for finding in report["findings"]
                  if finding["risk"] == "high" and "path" in finding}
    lines = [
        f'# Package audit — {report["package"]}',
        "",
        f'- Risk **{risk_labels[report["risk"]]}**',
        f'- Execution {report["backend"]} / {report["status"]} / '
        f'exit code {report["execution"]["exit_code"]}',
        f'- Canary search `{report["search"]["stopped_reason"]}`',
        "",
        "## File changes between snapshots",
        "",
    ]

    for change in report["changes"]:
        path = change["path"]
        added = change["added_lines"]
        removed = change["removed_lines"]
        evidence = f" (+{len(added)} lines / -{len(removed)} lines)" if added is not None else ""
        high = path in high_paths
        mark = "🔴 " if high else ""
        lines.append(_highlight(f'- {mark}`{path}` {change["change"]}{evidence}', high, color))
        if high and added:
            lines.extend(f"  - Added `{line}`" for line in added)
    if not report["changes"]:
        lines.append("- No file changes")

    lines.extend(["", "## Findings", ""])
    for finding in report["findings"]:
        label = FINDING_LABELS[finding["code"]]
        if "attempt" in finding:
            attempt = finding["attempt"]
            target = f'{attempt["host"]}:{attempt["port"]}'
            lines.append(f'- {label} `{target}` (recorded only)')
        else:
            high = finding["risk"] == "high"
            mark = "🔴 " if high else ""
            lines.append(_highlight(f'- {mark}{label} `{finding["path"]}`', high, color))
    if not report["findings"]:
        message = "No findings" if report["status"] == "complete" else "Audit incomplete"
        lines.append(f"- {message}")
    return "\n".join(lines) + "\n"


def _highlight(line: str, high: bool, color: bool) -> str:
    return f"\x1b[31m{line}\x1b[0m" if high and color else line
