#!/usr/bin/env python3
"""Install `ja-math-glossary` skill for local CLI agents and optionally build a ZIP for Web apps.

Supported targets:
- Antigravity (App & CLI): ~/.gemini/config/skills/ja-math-glossary
- Claude Code:             ~/.claude/skills/ja-math-glossary
- Codex CLI / Agent Skills: ~/.agents/skills/ja-math-glossary
- Web apps (Claude / ChatGPT): ZIP archive via --zip

By default, installs symbolic links pointing directly to this repository's
`ja-math-glossary/` directory so `git pull` updates all local agents at once.
Use `--copy` if you prefer independent copies instead of symlinks.
"""

from __future__ import annotations

import argparse
import os
import pathlib
import shutil
import subprocess
import sys
import zipfile

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_SKILL_DIR = REPO_ROOT / "ja-math-glossary"
DEFAULT_ZIP_OUT = pathlib.Path.home() / ".cache" / "llm-prompts" / "ja-math-glossary.zip"


def install_one(src: pathlib.Path, dest: pathlib.Path, copy_mode: bool, force: bool) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)

    is_junction = hasattr(dest, "is_junction") and dest.is_junction()
    if dest.is_symlink() or is_junction:
        if not copy_mode and dest.resolve() == src.resolve():
            print(f"[ok] link already up-to-date: {dest} -> {src}")
            return
        if is_junction:
            dest.rmdir()
        else:
            dest.unlink()
    elif dest.exists():
        if not force:
            raise RuntimeError(
                f"{dest} already exists and is not a symlink/junction. "
                "Re-run with --force to replace it."
            )
        if dest.is_dir():
            shutil.rmtree(dest)
        else:
            dest.unlink()

    if copy_mode:
        shutil.copytree(src, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
        print(f"[copied] {dest} <- {src}")
    else:
        try:
            dest.symlink_to(src, target_is_directory=True)
            print(f"[linked] {dest} -> {src}")
        except OSError as exc:
            if os.name == "nt":
                # Windows without Developer Mode/Admin: fall back to directory junction (no elevation needed)
                res = subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(dest), str(src)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if res.returncode == 0:
                    print(f"[junction] {dest} -> {src}")
                    return
            raise RuntimeError(
                f"Failed to create symlink {dest} -> {src}: {exc}\n"
                "Tip: re-run with --copy to install a standalone copy instead."
            ) from exc


def build_zip(src: pathlib.Path, zip_path: pathlib.Path) -> None:
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(src.rglob("*")):
            if path.is_dir():
                continue
            if "__pycache__" in path.parts or path.suffix == ".pyc" or path.name == ".DS_Store":
                continue
            arcname = pathlib.Path(src.name) / path.relative_to(src)
            zf.write(path, arcname)
    print(f"[zipped] {zip_path} ({zip_path.stat().st_size} bytes)")


def verify_lookup(skill_dir: pathlib.Path) -> None:
    lookup = skill_dir / "scripts" / "lookup.py"
    if not lookup.is_file():
        raise RuntimeError(f"lookup.py not found at {lookup}")
    res = subprocess.run(
        [sys.executable, str(lookup), "isogeny"],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0 or "同種写像" not in res.stdout:
        raise RuntimeError(
            f"lookup.py verification failed at {lookup} (exit={res.returncode}):\n"
            f"{res.stdout}\n{res.stderr}"
        )


def main() -> int:
    p = argparse.ArgumentParser(description="Install ja-math-glossary skill for local agents.")
    p.add_argument("--skill-dir", type=pathlib.Path, default=DEFAULT_SKILL_DIR)
    p.add_argument("--agy", action="store_true", help="Install for Antigravity (~/.gemini/config/skills/ja-math-glossary).")
    p.add_argument("--claude", action="store_true", help="Install for Claude Code (~/.claude/skills/ja-math-glossary).")
    p.add_argument("--codex", action="store_true", help="Install for Codex / Agent Skills (~/.agents/skills/ja-math-glossary).")
    p.add_argument("--all", action="store_true", help="Install for Antigravity, Claude Code, and Codex.")
    p.add_argument("--copy", action="store_true", help="Copy files instead of creating symlinks.")
    p.add_argument("--force", action="store_true", help="Overwrite existing non-symlink directory.")
    p.add_argument("--zip", action="store_true", help="Also build a ZIP archive for Web chat skill upload.")
    p.add_argument("--zip-out", type=pathlib.Path, default=DEFAULT_ZIP_OUT, help="Output path for --zip.")
    args = p.parse_args()

    src = args.skill_dir.resolve()
    if not (src / "SKILL.md").is_file():
        print(f"error: SKILL.md not found in {src}", file=sys.stderr)
        return 1

    want_agy = args.agy or args.all
    want_claude = args.claude or args.all
    want_codex = args.codex or args.all

    # Default to --all when no specific target flag is given (unless only --zip was requested)
    if not (want_agy or want_claude or want_codex or args.zip):
        want_agy = want_claude = want_codex = True

    home = pathlib.Path.home()
    targets: list[pathlib.Path] = []
    if want_agy:
        targets.append(home / ".gemini" / "config" / "skills" / src.name)
    if want_claude:
        targets.append(home / ".claude" / "skills" / src.name)
    if want_codex:
        targets.append(home / ".agents" / "skills" / src.name)

    try:
        for dest in targets:
            install_one(src, dest, copy_mode=args.copy, force=args.force)
            verify_lookup(dest)
        if args.zip:
            build_zip(src, args.zip_out)
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print("[done] ja-math-glossary installation & lookup.py verification succeeded.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
