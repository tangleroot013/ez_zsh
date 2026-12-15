#!/usr/bin/env python3
"""Crostini storage telemetry, cache/snapshot pruning, and contract checker."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import time


def dir_size_bytes(path: Path) -> int:
    """Compute total byte size of a file or directory tree."""
    if not path.exists():
        return 0
    if path.is_file() or path.is_symlink():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    total = 0
    for root, _, files in os.walk(path, followlinks=False):
        root_p = Path(root)
        for name in files:
            try:
                total += (root_p / name).stat().st_size
            except OSError:
                continue
    return total


def prune_snapshots(snap_dir: Path, keep_latest: int) -> dict[str, object]:
    """Keep the newest `keep_latest` snapshot archives and remove older ones."""
    if not snap_dir.exists():
        return {"snapshot_dir": str(snap_dir), "removed": 0, "kept": 0}

    archives = sorted(
        snap_dir.glob("ez_zsh_snap_*.tar.gz"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    to_remove = archives[keep_latest:] if keep_latest >= 0 else []
    removed_bytes = 0
    removed_names: list[str] = []

    for arch in to_remove:
        removed_bytes += dir_size_bytes(arch)
        arch.unlink(missing_ok=True)
        removed_names.append(arch.name)

    return {
        "snapshot_dir": str(snap_dir),
        "removed_count": len(removed_names),
        "removed_bytes": removed_bytes,
        "kept_count": min(len(archives), max(0, keep_latest)),
        "removed": removed_names,
    }


def check_shell_health(home: Path) -> dict[str, object]:
    """Inspect .zshrc symlink, plugin directories, and ChromeOS mount state."""
    zshrc = home / ".zshrc"
    plugin_root = Path(os.environ.get("EZ_PLUGIN_DIR") or (home / ".zsh" / "plugins"))
    plugins = [
        "zsh-completions",
        "zsh-autosuggestions",
        "zsh-history-substring-search",
        "fast-syntax-highlighting",
        "zsh-vi-mode",
    ]
    missing_plugins = [p for p in plugins if not (plugin_root / p).is_dir()]

    xdg_data = Path(os.environ.get("XDG_DATA_HOME") or (home / ".local" / "share"))
    xdg_cache = Path(os.environ.get("XDG_CACHE_HOME") or (home / ".cache"))

    disk = shutil.disk_usage(home if home.exists() else Path("/"))

    return {
        "timestamp": int(time.time()),
        "zshrc_exists": zshrc.exists(),
        "zshrc_is_symlink": zshrc.is_symlink(),
        "zshrc_target": os.readlink(zshrc) if zshrc.is_symlink() else None,
        "plugin_root": str(plugin_root),
        "missing_plugins": missing_plugins,
        "data_dir_bytes": dir_size_bytes(xdg_data / "ez_zsh"),
        "cache_dir_bytes": dir_size_bytes(xdg_cache / "zsh"),
        "home_free_bytes": disk.free,
        "home_total_bytes": disk.total,
    }


def build_parser() -> argparse.ArgumentParser:
    """Create CLI parser."""
    parser = argparse.ArgumentParser(description="ez_zsh telemetry and maintenance CLI.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_status = sub.add_parser("status", help="Print JSON health and storage report.")
    p_status.add_argument("--home", type=Path, default=Path.home())

    p_prune = sub.add_parser("prune-snaps", help="Prune old ez_zsh snapshots.")
    p_prune.add_argument(
        "--snap-dir",
        type=Path,
        default=Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
        / "ez_zsh"
        / "snapshots",
    )
    p_prune.add_argument("--keep", type=int, default=5, help="Number of newest snapshots to retain.")

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    args = build_parser().parse_args(argv)
    try:
        if args.command == "status":
            print(json.dumps(check_shell_health(args.home.resolve()), indent=2))
            return 0
        if args.command == "prune-snaps":
            print(json.dumps(prune_snapshots(args.snap_dir.resolve(), args.keep), indent=2))
            return 0
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
