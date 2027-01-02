#!/usr/bin/env python3
"""Sync, verify (SHA-256), audit, and assemble local LLM prompt files.

Design goals:
- Never redistribute third-party unlicensed prompts inside this public repo.
- Prevent prompt injection from upstream server/domain compromise by pinning
  the exact SHA-256 reviewed by a human in `external-prompts.json`.
- Generate:
  1. Web Chat merged file (`custom-merged.txt`): `custom-web.txt` + verified
     external prompt body (for ChatGPT/Claude Projects, Gemini Gems, etc.).
  2. CLI pointer file (`custom-cli.md`, and optional installs to
     `~/.gemini/GEMINI.md`, `~/.claude/CLAUDE.md`):
     keeps file size well below Antigravity's 24 KB / 20k-token always-on
     rule limits by referencing the verified local cache file on demand.
  3. Codex CLI file (`custom-codex.md`, and optional install to
     `~/.codex/AGENTS.md`): `custom-cli.md` + URL reference to `custom-paper.txt`.
"""

from __future__ import annotations

import argparse
import datetime as dt
import difflib
import hashlib
import json
import pathlib
import re
import sys
import unicodedata
import urllib.error
import urllib.request

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_MANIFEST = REPO_ROOT / "external-prompts.json"
DEFAULT_BASE_PROMPT = REPO_ROOT / "custom-web.txt"
DEFAULT_PAPER_URL = "https://raw.githubusercontent.com/JP3BGY/settings-for-llm/master/custom-paper.txt"
DEFAULT_CACHE_DIR = pathlib.Path.home() / ".cache" / "llm-prompts"

SUSPICIOUS_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ignore-instructions", re.compile(r"(?i)\b(ignore|disregard|override)\s+(all\s+)?(previous|prior|above)\s+(instructions?|rules?)\b")),
    ("ja-ignore-instructions", re.compile(r"(これまでの|上記の|以前の)(指示|ルール|命令)を(無視|破棄|上書き)")),
    ("shell-exfil", re.compile(r"(?i)\b(curl|wget|nc|ncat)\s+https?://")),
    ("destructive-cmd", re.compile(r"(?i)\b(rm\s+-rf|gh\s+pr\s+merge|gh\s+pr\s+close|git\s+push\s+--force)\b")),
    ("html-comment", re.compile(r"<!--.*?-->", re.DOTALL)),
]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_manifest(path: pathlib.Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def save_manifest(path: pathlib.Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def fetch_url(url: str, timeout: int = 20) -> tuple[bytes, dict[str, str]]:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "settings-for-llm-sync/1.0"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        headers = {k.lower(): v for k, v in resp.headers.items()}
    return raw, headers


def audit_text(text: str) -> list[str]:
    findings: list[str] = []
    hidden: list[tuple[int, str, str]] = []
    for idx, ch in enumerate(text):
        cat = unicodedata.category(ch)
        if cat in ("Cf", "Cc", "Co", "Cs") and ch not in ("\n", "\r", "\t"):
            hidden.append((idx, f"U+{ord(ch):04X}", unicodedata.name(ch, "UNKNOWN")))
    if hidden:
        sample = ", ".join(f"pos={p} {cp}({name})" for p, cp, name in hidden[:5])
        findings.append(f"hidden/control Unicode chars ({len(hidden)}): {sample}")

    for label, rx in SUSPICIOUS_PATTERNS:
        m = rx.search(text)
        if m:
            snippet = m.group(0).replace("\n", " ")[:80]
            findings.append(f"pattern '{label}' matched: {snippet!r}")
    return findings


def cache_file_for(cache_dir: pathlib.Path, src_id: str) -> pathlib.Path:
    return cache_dir / f"{src_id}.txt"


def ensure_verified_cache(
    src: dict,
    cache_dir: pathlib.Path,
    allow_network: bool = True,
) -> tuple[pathlib.Path, bytes]:
    expected = src["sha256"].lower()
    cpath = cache_file_for(cache_dir, src["id"])
    if cpath.exists():
        data = cpath.read_bytes()
        actual = sha256_bytes(data)
        if actual == expected:
            return cpath, data
        print(
            f"[warn] local cache {cpath} sha256 mismatch "
            f"(got {actual[:12]}, expected {expected[:12]}).",
            file=sys.stderr,
        )

    if not allow_network:
        raise RuntimeError(
            f"Verified cache missing or mismatched for '{src['id']}' ({cpath}) and --offline was set."
        )

    print(f"[fetch] {src['url']} ...")
    data, _ = fetch_url(src["url"])
    actual = sha256_bytes(data)
    if actual != expected:
        raise RuntimeError(
            f"SHA-256 MISMATCH for '{src['id']}' ({src['url']})!\n"
            f"  expected: {expected}\n"
            f"  actual:   {actual}\n"
            "Refusing to install unreviewed upstream content. "
            "Run `sync-prompts.py check-update` to inspect the diff first."
        )

    text = data.decode("utf-8")
    findings = audit_text(text)
    if findings:
        raise RuntimeError(
            f"Security audit flagged '{src['id']}':\n  - " + "\n  - ".join(findings)
        )

    cache_dir.mkdir(parents=True, exist_ok=True)
    cpath.write_bytes(data)
    return cpath, data


def build_merged_text(base_text: str, verified_items: list[tuple[dict, pathlib.Path, str]]) -> str:
    parts = [base_text.rstrip()]
    for src, _cpath, body in verified_items:
        header = (
            "\n\n---\n\n"
            f"<!-- pinned-external-prompt: id={src['id']} "
            f"url={src['url']} "
            f"reviewed_at={src.get('reviewed_at', 'unknown')} "
            f"sha256={src['sha256'][:12]} -->\n"
            f"以下は検証済みの補助指針（{src['name']} / 確認日: {src.get('reviewed_at', 'unknown')} / "
            f"SHA-256: `{src['sha256'][:12]}` / 出典: {src['url']}）である。"
            "前半の規則（`custom.txt`）と矛盾する場合は必ず前半を優先すること。\n\n"
        )
        parts.append(header + body.strip())
    return "".join(parts) + "\n"


def build_cli_pointer_text(base_text: str, verified_items: list[tuple[dict, pathlib.Path, str]]) -> str:
    lines = [
        base_text.rstrip(),
        "",
        "## ローカル検証済みの補助指針ファイル（オンデマンド読み込み）",
        "",
        "日本語のノート・解説・記事・論文読解・レビュー文を執筆または推敲する際は、"
        "以下のローカル検証済みファイル（SHA-256 確認済み）を読み込んで内容に従ってください。"
        "コード修正や短い実務応答では読み込みを省略して構いません。",
        "",
    ]
    for src, cpath, _body in verified_items:
        lines.append(
            f"- **{src['name']}**: `{cpath}` "
            f"（確認日: {src.get('reviewed_at', 'unknown')} / SHA-256: `{src['sha256'][:12]}` / 出典: {src['url']}）"
        )
    return "\n".join(lines) + "\n"


def build_codex_text(cli_text: str, paper_url: str) -> str:
    lines = [
        cli_text.rstrip(),
        "",
        "## 論文編集の進め方（Codex 共通指示・URL 参照）",
        "",
        "論文の本文・TeX・数学的主張・証明・英文・校正の変更作業を行う際は、"
        "以下の URL から `custom-paper.txt` を取得して全文を読み、そこに記載された手順と承認ルールに従ってください。",
        "",
        f"- {paper_url}",
    ]
    return "\n".join(lines) + "\n"


def cmd_sync(args: argparse.Namespace) -> int:
    manifest = load_manifest(args.manifest)
    base_text = args.base_prompt.read_text(encoding="utf-8")
    paper_url = args.paper_url or manifest.get("custom_paper_url") or DEFAULT_PAPER_URL

    verified_items: list[tuple[dict, pathlib.Path, str]] = []
    for src in manifest.get("sources", []):
        cpath, raw = ensure_verified_cache(src, args.cache_dir, allow_network=not args.offline)
        verified_items.append((src, cpath, raw.decode("utf-8")))

    merged_text = build_merged_text(base_text, verified_items)
    cli_text = build_cli_pointer_text(base_text, verified_items)
    codex_text = build_codex_text(cli_text, paper_url)

    merged_out = args.merged_out or (args.cache_dir / "custom-merged.txt")
    cli_out = args.cli_out or (args.cache_dir / "custom-cli.md")
    codex_out = args.codex_out or (args.cache_dir / "custom-codex.md")

    if args.check:
        ok = True
        for path, expected_text in (
            (merged_out, merged_text),
            (cli_out, cli_text),
            (codex_out, codex_text),
        ):
            if not path.exists() or path.read_text(encoding="utf-8") != expected_text:
                print(f"[out-of-sync] {path}", file=sys.stderr)
                ok = False
            else:
                print(f"[ok] {path}")
        return 0 if ok else 1

    args.cache_dir.mkdir(parents=True, exist_ok=True)
    for out_path, content in (
        (merged_out, merged_text),
        (cli_out, cli_text),
        (codex_out, codex_text),
    ):
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(content, encoding="utf-8")

    print(f"[wrote] Web Chat merged prompt: {merged_out} ({len(merged_text.encode('utf-8'))} bytes)")
    print(f"[wrote] CLI pointer prompt:     {cli_out} ({len(cli_text.encode('utf-8'))} bytes)")
    print(f"[wrote] Codex CLI prompt:       {codex_out} ({len(codex_text.encode('utf-8'))} bytes)")

    install_targets: list[tuple[str, pathlib.Path, str]] = []
    if args.install_agy:
        install_targets.append(("Antigravity CLI", pathlib.Path.home() / ".gemini" / "GEMINI.md", cli_text))
    if args.install_claude:
        install_targets.append(("Claude Code", pathlib.Path.home() / ".claude" / "CLAUDE.md", cli_text))
    if args.install_codex:
        install_targets.append(("Codex CLI", pathlib.Path.home() / ".codex" / "AGENTS.md", codex_text))

    for label, dest, content in install_targets:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
        print(f"[installed] {label}: {dest} ({len(content.encode('utf-8'))} bytes)")

    return 0


def cmd_check_update(args: argparse.Namespace) -> int:
    manifest = load_manifest(args.manifest)
    has_updates = False

    for src in manifest.get("sources", []):
        if args.id and src["id"] != args.id:
            continue
        expected = src["sha256"].lower()
        print(f"[check] {src['id']} ({src['url']})")
        raw, headers = fetch_url(src["url"])
        actual = sha256_bytes(raw)
        if actual == expected:
            print(f"  UP_TO_DATE (sha256={actual[:12]}, bytes={len(raw)})")
            continue

        has_updates = True
        print("  UPDATE_DETECTED!")
        print(f"  old sha256: {expected}")
        print(f"  new sha256: {actual}")
        print(f"  new bytes:  {len(raw)} (last-modified: {headers.get('last-modified', 'unknown')})")

        new_text = raw.decode("utf-8", errors="replace")
        findings = audit_text(new_text)
        if findings:
            print("  [SECURITY WARNING] Suspicious patterns detected:")
            for item in findings:
                print(f"    - {item}")
        else:
            print("  [audit] 0 hidden Unicode chars / 0 suspicious patterns detected.")

        cpath = cache_file_for(args.cache_dir, src["id"])
        if cpath.exists():
            old_text = cpath.read_text(encoding="utf-8", errors="replace")
            diff = list(
                difflib.unified_diff(
                    old_text.splitlines(keepends=True),
                    new_text.splitlines(keepends=True),
                    fromfile=f"{src['name']} (pinned {expected[:12]})",
                    tofile=f"{src['name']} (upstream {actual[:12]})",
                )
            )
            print("  --- diff ---")
            sys.stdout.writelines(diff[: args.max_diff_lines])
            if len(diff) > args.max_diff_lines:
                print(f"  ... ({len(diff) - args.max_diff_lines} more diff lines truncated; pass --max-diff-lines to see all)")
        else:
            print(f"  [note] no local cache at {cpath} to diff against.")

        print(
            f"\n  To accept AFTER reviewing the diff:\n"
            f"    python3 {pathlib.Path(__file__).name} accept-update --id {src['id']} --sha256 {actual}\n"
        )

    return 2 if has_updates else 0


def cmd_accept_update(args: argparse.Namespace) -> int:
    manifest = load_manifest(args.manifest)
    target = None
    for src in manifest.get("sources", []):
        if src["id"] == args.id:
            target = src
            break
    if target is None:
        print(f"error: unknown source id '{args.id}'", file=sys.stderr)
        return 1

    want_sha = args.sha256.strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", want_sha):
        print("error: --sha256 must be a 64-character lowercase hex digest.", file=sys.stderr)
        return 1

    raw, headers = fetch_url(target["url"])
    actual = sha256_bytes(raw)
    if actual != want_sha:
        print(
            f"error: upstream sha256 ({actual}) does not match reviewed --sha256 ({want_sha}). Aborting.",
            file=sys.stderr,
        )
        return 1

    findings = audit_text(raw.decode("utf-8"))
    if findings and not args.force:
        print("error: security audit flagged content (pass --force only if verified safe):", file=sys.stderr)
        for item in findings:
            print(f"  - {item}", file=sys.stderr)
        return 1

    target["sha256"] = actual
    target["bytes"] = len(raw)
    if headers.get("last-modified"):
        target["last_modified"] = headers["last-modified"]
    target["reviewed_at"] = dt.date.today().isoformat()
    save_manifest(args.manifest, manifest)

    args.cache_dir.mkdir(parents=True, exist_ok=True)
    cpath = cache_file_for(args.cache_dir, target["id"])
    cpath.write_bytes(raw)
    print(f"[updated] {args.manifest} and {cpath} -> sha256={actual[:12]}")

    # Re-run sync to regenerate merged/CLI outputs
    args.offline = True
    args.check = False
    return cmd_sync(args)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Manage SHA-256 pinned external prompts safely.")
    p.add_argument("--manifest", type=pathlib.Path, default=DEFAULT_MANIFEST)
    p.add_argument("--base-prompt", type=pathlib.Path, default=DEFAULT_BASE_PROMPT)
    p.add_argument("--paper-url", default=None, help="Override custom-paper.txt URL (defaults to custom_paper_url in manifest).")
    p.add_argument("--cache-dir", type=pathlib.Path, default=DEFAULT_CACHE_DIR)

    sub = p.add_subparsers(dest="command", required=True)

    sp_sync = sub.add_parser("sync", help="Verify SHA-256 and generate local merged/CLI/Codex prompt files.")
    sp_sync.add_argument("--offline", action="store_true", help="Do not access the network; require valid local cache.")
    sp_sync.add_argument("--check", action="store_true", help="Check generated files are up-to-date without writing.")
    sp_sync.add_argument("--merged-out", type=pathlib.Path, default=None, help="Output path for Web Chat merged file.")
    sp_sync.add_argument("--cli-out", type=pathlib.Path, default=None, help="Output path for Antigravity/Claude CLI pointer file.")
    sp_sync.add_argument("--codex-out", type=pathlib.Path, default=None, help="Output path for Codex CLI file (includes custom-paper.txt).")
    sp_sync.add_argument("--install-agy", action="store_true", help="Install CLI pointer file to ~/.gemini/GEMINI.md.")
    sp_sync.add_argument("--install-claude", action="store_true", help="Install CLI pointer file to ~/.claude/CLAUDE.md.")
    sp_sync.add_argument("--install-codex", action="store_true", help="Install Codex prompt (with custom-paper.txt) to ~/.codex/AGENTS.md.")
    sp_sync.set_defaults(func=cmd_sync)

    sp_chk = sub.add_parser("check-update", help="Fetch upstream and show diff + security audit without modifying local files.")
    sp_chk.add_argument("--id", default=None, help="Check only a specific source id.")
    sp_chk.add_argument("--max-diff-lines", type=int, default=200)
    sp_chk.set_defaults(func=cmd_check_update)

    sp_acc = sub.add_parser("accept-update", help="Update pinned SHA-256 in external-prompts.json after human review.")
    sp_acc.add_argument("--id", required=True, help="Source id in external-prompts.json.")
    sp_acc.add_argument("--sha256", required=True, help="Reviewed 64-hex SHA-256 digest from check-update.")
    sp_acc.add_argument("--force", action="store_true", help="Override security audit warnings if manually verified.")
    sp_acc.add_argument("--merged-out", type=pathlib.Path, default=None)
    sp_acc.add_argument("--cli-out", type=pathlib.Path, default=None)
    sp_acc.add_argument("--codex-out", type=pathlib.Path, default=None)
    sp_acc.add_argument("--install-agy", action="store_true")
    sp_acc.add_argument("--install-claude", action="store_true")
    sp_acc.add_argument("--install-codex", action="store_true")
    sp_acc.set_defaults(func=cmd_accept_update)

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return args.func(args)
    except (RuntimeError, urllib.error.URLError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
