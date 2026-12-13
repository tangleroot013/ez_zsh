#!/usr/bin/env python3
"""Local personalization, privacy scrubbing, and compact storage for ez_zsh."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys


SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)(api[_-]?key|secret|token|password|passwd|authorization)\s*[:=]\s*['\"]?[^\s'\";]+"),
    re.compile(r"\b(gh[pousr]_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16})\b"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._-]{16,}"),
)


def resolve_storage_root() -> Path:
    """Resolve the local XDG data directory for ez_zsh state."""
    xdg_data = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    root = Path(xdg_data) / "ez_zsh"
    (root / "profiles").mkdir(parents=True, exist_ok=True)
    (root / "privacy").mkdir(parents=True, exist_ok=True)
    return root


def sha256_text(content: str) -> str:
    """Return hex SHA-256 digest for deduplication and integrity checks."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def redact_text(text: str) -> tuple[str, int]:
    """Redact credential-like patterns from text and return (redacted_text, match_count)."""
    count = 0
    current = text
    for pattern in SECRET_PATTERNS:
        current, n = pattern.subn("[REDACTED]", current)
        count += n
    return current, count


def save_profile(root: Path, profile_name: str, updates: dict[str, str], compact: bool) -> Path:
    """Merge personalization key/values into a local profile JSON file."""
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", profile_name) or "default"
    path = root / "profiles" / f"{safe_name}.json"

    existing: dict[str, object] = {}
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8"))

    prefs = existing.get("preferences")
    if not isinstance(prefs, dict):
        prefs = {}

    for key, val in updates.items():
        redacted_val, _ = redact_text(val)
        prefs[key] = redacted_val

    payload = {
        "profile": safe_name,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "preferences": prefs,
    }
    serialized = json.dumps(payload, separators=(",", ":")) if compact else json.dumps(payload, indent=2)
    path.write_text(serialized + "\n", encoding="utf-8")
    return path


def append_ndjson_dedup(ndjson_path: Path, record: dict[str, object]) -> bool:
    """Append a compact NDJSON record if its SHA-256 hash is not already present."""
    digest = sha256_text(json.dumps(record, sort_keys=True, separators=(",", ":")))
    record_with_hash = {**record, "sha256": digest}
    line = json.dumps(record_with_hash, separators=(",", ":")) + "\n"

    seen_hashes: set[str] = set()
    if ndjson_path.exists():
        for existing_line in ndjson_path.read_text(encoding="utf-8").splitlines():
            if not existing_line.strip():
                continue
            try:
                parsed = json.loads(existing_line)
                if isinstance(parsed, dict) and isinstance(parsed.get("sha256"), str):
                    seen_hashes.add(parsed["sha256"])
            except json.JSONDecodeError:
                continue

    if digest in seen_hashes:
        return False

    with ndjson_path.open("a", encoding="utf-8") as fh:
        fh.write(line)
    return True


def audit_history(root: Path, history_path: Path) -> dict[str, object]:
    """Scan Zsh history for sensitive patterns and log findings in compact NDJSON."""
    if not history_path.exists():
        return {"history_exists": False, "flagged_lines": 0, "total_lines": 0}

    raw_lines = history_path.read_text(encoding="utf-8", errors="replace").splitlines()
    flagged = 0
    for idx, line in enumerate(raw_lines, start=1):
        _, matches = redact_text(line)
        if matches > 0:
            flagged += 1
            append_ndjson_dedup(
                root / "privacy" / "history_audit.ndjson",
                {
                    "ts": datetime.now(timezone.utc).isoformat(),
                    "line_no": idx,
                    "matches": matches,
                    "line_hash": sha256_text(line)[:16],
                },
            )

    return {
        "history_exists": True,
        "total_lines": len(raw_lines),
        "flagged_lines": flagged,
        "audit_log": str(root / "privacy" / "history_audit.ndjson"),
    }


def parse_kv_pairs(pairs: list[str]) -> dict[str, str]:
    """Parse KEY=VALUE items into a dictionary."""
    result: dict[str, str] = {}
    for item in pairs:
        if "=" not in item:
            raise ValueError(f"Invalid preference '{item}'; expected KEY=VALUE.")
        k, v = item.split("=", 1)
        k = k.strip()
        if not k:
            raise ValueError(f"Empty preference key in '{item}'.")
        result[k] = v
    return result


def build_parser() -> argparse.ArgumentParser:
    """Create CLI argument parser."""
    parser = argparse.ArgumentParser(description="ez_zsh personalization, privacy, and storage CLI.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_set = sub.add_parser("set-pref", help="Save personalization preferences to a local profile.")
    p_set.add_argument("--profile", default="default", help="Profile name.")
    p_set.add_argument("--compact", action="store_true", help="Write compact single-line JSON.")
    p_set.add_argument("pairs", nargs="+", help="KEY=VALUE preference pairs.")

    p_show = sub.add_parser("show-profile", help="Print a stored profile.")
    p_show.add_argument("--profile", default="default", help="Profile name.")

    p_redact = sub.add_parser("redact-stdin", help="Redact sensitive tokens from stdin.")
    p_redact.add_argument("--quiet-stats", action="store_true", help="Suppress stderr match summary.")

    p_audit = sub.add_parser("audit-history", help="Scan Zsh history for potential secrets.")
    p_audit.add_argument(
        "--history-file",
        type=Path,
        default=Path(os.environ.get("HISTFILE") or str(Path.home() / ".zsh_history")),
        help="Path to Zsh history file.",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    parser = build_parser()
    args = parser.parse_args(argv)
    root = resolve_storage_root()

    try:
        if args.command == "set-pref":
            prefs = parse_kv_pairs(args.pairs)
            out_path = save_profile(root, args.profile, prefs, compact=args.compact)
            print(json.dumps({"saved": str(out_path), "keys": list(prefs.keys())}, indent=2))
            return 0

        if args.command == "show-profile":
            safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", args.profile) or "default"
            path = root / "profiles" / f"{safe_name}.json"
            if not path.exists():
                print(json.dumps({"profile": safe_name, "exists": False}))
                return 1
            print(path.read_text(encoding="utf-8").strip())
            return 0

        if args.command == "redact-stdin":
            raw = sys.stdin.read()
            redacted, count = redact_text(raw)
            sys.stdout.write(redacted)
            if not args.quiet_stats:
                sys.stderr.write(f"[ez_vault] redacted_matches={count}\n")
            return 0

        if args.command == "audit-history":
            report = audit_history(root, args.history_file)
            print(json.dumps(report, indent=2))
            return 0

    except (ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    return 1


if __name__ == "__main__":
    sys.exit(main())
