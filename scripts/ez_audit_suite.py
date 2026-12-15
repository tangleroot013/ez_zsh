#!/usr/bin/env python3
"""Audit ez_zsh configuration order, plugin presence, and Crostini storage layout."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import sys


REQUIRED_SECTIONS: tuple[str, ...] = (
    "1. Environment",
    "2. History",
    "3. fpath",
    "4. Syntax highlighting",
    "5. Autosuggestions",
    "6. Vi mode",
    "zvm_after_init",
    "8. Optional tools",
    "9a. Shell options",
    "9b. Aliases",
    "9c. Functions",
    "9d. Key bindings",
)

EXPECTED_PLUGINS: tuple[str, ...] = (
    "zsh-completions",
    "zsh-autosuggestions",
    "zsh-history-substring-search",
    "fast-syntax-highlighting",
    "zsh-vi-mode",
)


def audit_zshrc(zshrc_path: Path) -> dict[str, object]:
    """Verify that .zshrc exists and contains expected ordered sections."""
    if not zshrc_path.exists():
        return {
            "exists": False,
            "is_symlink": False,
            "missing_sections": list(REQUIRED_SECTIONS),
            "in_order": False,
        }

    content = zshrc_path.read_text(encoding="utf-8", errors="replace")
    positions: list[int] = []
    missing: list[str] = []

    for section in REQUIRED_SECTIONS:
        idx = content.find(section)
        if idx == -1:
            missing.append(section)
        else:
            positions.append(idx)

    in_order = (not missing) and (positions == sorted(positions))
    return {
        "exists": True,
        "is_symlink": zshrc_path.is_symlink(),
        "resolved_path": str(zshrc_path.resolve()),
        "line_count": len(content.splitlines()),
        "missing_sections": missing,
        "in_order": in_order,
    }


def audit_plugins(plugin_dir: Path) -> dict[str, object]:
    """Check installed Zsh plugin directories."""
    present: list[str] = []
    missing: list[str] = []
    for name in EXPECTED_PLUGINS:
        if (plugin_dir / name).is_dir():
            present.append(name)
        else:
            missing.append(name)
    return {
        "plugin_dir": str(plugin_dir),
        "present": present,
        "missing": missing,
    }


def audit_storage(home_dir: Path) -> dict[str, object]:
    """Summarize XDG data/cache paths and Linux home filesystem free space."""
    xdg_data = Path(os.environ.get("XDG_DATA_HOME") or (home_dir / ".local" / "share"))
    xdg_cache = Path(os.environ.get("XDG_CACHE_HOME") or (home_dir / ".cache"))
    usage = shutil.disk_usage(home_dir if home_dir.exists() else Path("/"))

    return {
        "home_dir": str(home_dir),
        "xdg_data_ez_zsh": str(xdg_data / "ez_zsh"),
        "xdg_cache_zsh": str(xdg_cache / "zsh"),
        "disk_total_gb": round(usage.total / (1024**3), 2),
        "disk_free_gb": round(usage.free / (1024**3), 2),
    }


def run_audit(repo_dir: Path, home_dir: Path, plugin_dir: Path) -> dict[str, object]:
    """Build complete audit report."""
    zshrc_report = audit_zshrc(home_dir / ".zshrc")
    plugin_report = audit_plugins(plugin_dir)
    storage_report = audit_storage(home_dir)

    script_checks = {
        "install.sh": (repo_dir / "install.sh").is_file(),
        "update.sh": (repo_dir / "update.sh").is_file(),
        "themes/starship.toml": (repo_dir / "themes" / "starship.toml").is_file(),
        "functions/extras.zsh": (repo_dir / "functions" / "extras.zsh").is_file(),
    }

    healthy = (
        bool(zshrc_report["exists"])
        and bool(zshrc_report["in_order"])
        and len(plugin_report["missing"]) == 0  # type: ignore[arg-type]
        and all(script_checks.values())
    )

    return {
        "healthy": healthy,
        "repo_dir": str(repo_dir),
        "scripts": script_checks,
        "zshrc": zshrc_report,
        "plugins": plugin_report,
        "storage": storage_report,
    }


def format_human(report: dict[str, object]) -> str:
    """Format report for readable terminal output."""
    zshrc = report["zshrc"]
    plugins = report["plugins"]
    storage = report["storage"]
    assert isinstance(zshrc, dict)
    assert isinstance(plugins, dict)
    assert isinstance(storage, dict)

    lines = [
        f"ez_zsh Audit : {'PASS' if report['healthy'] else 'WARN'}",
        f"Repo Dir   : {report['repo_dir']}",
        f".zshrc     : exists={zshrc.get('exists')} symlink={zshrc.get('is_symlink')} in_order={zshrc.get('in_order')} lines={zshrc.get('line_count')}",
        f"Plugins OK : {len(plugins.get('present', []))}/{len(EXPECTED_PLUGINS)} (missing: {', '.join(plugins.get('missing', [])) or 'none'})",
        f"Disk (HOME): {storage.get('disk_free_gb')} GB free / {storage.get('disk_total_gb')} GB total",
    ]
    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI flags."""
    default_repo = Path(__file__).resolve().parent.parent
    default_home = Path.home()
    default_plugins = Path(os.environ.get("EZ_PLUGIN_DIR") or (default_home / ".zsh" / "plugins"))

    parser = argparse.ArgumentParser(description="Audit ez_zsh setup and Crostini storage.")
    parser.add_argument("--repo-dir", type=Path, default=default_repo, help="Path to ez_zsh repo.")
    parser.add_argument("--home-dir", type=Path, default=default_home, help="User home directory.")
    parser.add_argument("--plugin-dir", type=Path, default=default_plugins, help="Zsh plugins directory.")
    parser.add_argument("--json", action="store_true", help="Print JSON output.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    args = parse_args(argv)
    report = run_audit(
        repo_dir=args.repo_dir.resolve(),
        home_dir=args.home_dir.resolve(),
        plugin_dir=args.plugin_dir.resolve(),
    )
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(format_human(report))
    return 0 if report["healthy"] else 1


if __name__ == "__main__":
    sys.exit(main())
