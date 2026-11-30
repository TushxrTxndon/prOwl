"""Public fields for the review overview, shared by live and recorded runs."""

import json
from pathlib import Path


def review_overview(box: Path, records: list[dict]) -> dict | None:
    start = next((row for row in records if row["kind"] == "run_start"), {})
    event = start.get("event", {})
    if event.get("type") != "pull_request":
        return None

    source = box / "review.json"
    try:
        data = None if source.is_symlink() else json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    evidence = next((row for row in reversed(records) if row["kind"] == "review_evidence"), {})
    if not isinstance(data, dict) or data.get("kind") != "review":
        data = {}
    evidence = data.get("evidence") or evidence
    if not data and not evidence:
        return None

    findings = [{key: row[key] for key in ("path", "line", "severity", "body", "side", "source_line", "anchored") if key in row}
                for row in data.get("findings", [])]
    return {"findings": findings, "completed": bool(data), "verdict": data.get("verdict"),
            "head": event.get("ref"), "base": event.get("base"),
            "evidence": {key: evidence[key] for key in (
                "files_changed", "patches_opened", "tests", "failure_counts", "new_failures", "coverage"
            ) if key in evidence}}
