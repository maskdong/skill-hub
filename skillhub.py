#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SkillHub — Zero-dependency local web wizard for unifying AI agent skills via symlinks.
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import socket
import sys
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

__version__ = "1.0.0"

APP_DIR = Path(__file__).resolve().parent
CONFIG_FILE = APP_DIR / ".skillhub_state.json"

HARNESSES = [
    {"id": "claude", "short": "C", "name": "Claude Code", "dir": "~/.claude/skills", "defaultOn": True},
    {"id": "codex", "short": "X", "name": "Codex", "dir": "~/.codex/skills", "defaultOn": True},
    {"id": "agy", "short": "A", "name": "Antigravity", "dir": "~/.gemini/config/skills", "defaultOn": True},
    {"id": "baiducx", "short": "B", "name": "Baidu-CX", "dir": "~/.baidu-cx/skills", "defaultOn": False},
]

COMMUNITY_SLUGS = {
    "brainstorming", "writing-plans", "executing-plans", "using-git-worktrees",
    "dispatching-parallel-agents", "subagent-driven-development", "test-driven-development",
    "systematic-debugging", "requesting-code-review", "receiving-code-review",
    "verification-before-completion", "finishing-a-development-branch",
    "writing-skills", "using-superpowers", "obsidian-markdown", "obsidian-bases",
    "json-canvas", "rederive",
}

INTERNAL_SLUGS = {
    "icafe-official", "icafe", "icode", "ku-doc-manage",
    "oneskill-recommend-search", "oneskill-version-manager",
    "skill-recommender", "get-ugate-token", "develop-complex-tasks",
}

IGNORE_NAMES = {".system", ".DS_Store", "__pycache__", ".git"}


def load_saved_config() -> dict:
    if CONFIG_FILE.exists():
        try:
            return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"vault": "~/.agents/skills"}


def save_config(cfg: dict) -> None:
    try:
        CONFIG_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def expand_path(p: str) -> Path:
    return Path(os.path.expanduser(p.strip())).absolute()


def compact_home(p: Path) -> str:
    home = str(Path.home())
    s = str(p)
    if s == home:
        return "~"
    return "~" + s[len(home):] if s.startswith(home + "/") else s


def find_skill_md(folder: Path):
    for name in ("SKILL.md", "skill.md"):
        cand = folder / name
        try:
            if cand.is_file():
                return cand
        except PermissionError:
            return None
    return None


def parse_frontmatter(md_path: Path) -> dict:
    try:
        text = md_path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return {"name": md_path.parent.name, "desc": ""}

    name = None
    desc = None
    m = re.match(r"^---\s*\n(.*?)\n---", text, re.DOTALL)
    if m:
        fm = m.group(1)
        nm = re.search(r"^name:\s*(.+)$", fm, re.MULTILINE)
        if nm:
            name = nm.group(1).strip().strip('"').strip("'")
        dm = re.search(r"^description:\s*(.*)$", fm, re.MULTILINE)
        if dm:
            val = dm.group(1).strip()
            if val in (">", ">-", "|", "|-", ""):
                lines = fm[dm.end():].splitlines()
                buf = []
                for line in lines:
                    if not line.strip():
                        if buf:
                            break
                        continue
                    if line.startswith(" ") or line.startswith("\t"):
                        buf.append(line.strip())
                    else:
                        break
                desc = " ".join(buf)
            else:
                desc = val.strip('"').strip("'")
    if not name:
        name = md_path.parent.name
    if not desc:
        for line in text.splitlines():
            s = line.strip()
            if s and not s.startswith("---"):
                desc = s.lstrip("#").strip()
                break
    return {"name": name, "desc": (desc or "")[:220]}


def hash_skill_dir(folder: Path) -> str:
    h = hashlib.md5()
    try:
        real_root = folder.resolve()
        files = []
        for dirpath, dirnames, filenames in os.walk(real_root):
            dirnames[:] = sorted(d for d in dirnames if d not in IGNORE_NAMES and not d.startswith("."))
            for fn in sorted(filenames):
                if fn in IGNORE_NAMES or fn == ".DS_Store":
                    continue
                fp = Path(dirpath) / fn
                rel = str(fp.relative_to(real_root))
                files.append((rel, fp))
        for rel, fp in files:
            h.update(rel.encode("utf-8"))
            h.update(b"\0")
            try:
                h.update(fp.read_bytes())
            except Exception:
                pass
    except Exception:
        pass
    return h.hexdigest()[:10]


def dir_mtime_label(folder: Path) -> str:
    md = find_skill_md(folder) or folder
    try:
        ts = md.stat().st_mtime
        return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return ""


def classify_slug(slug: str) -> str:
    if slug in COMMUNITY_SLUGS:
        return "community"
    if slug in INTERNAL_SLUGS or slug.startswith("oneskill-"):
        return "internal"
    return "custom"


def same_real_path(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except Exception:
        return os.path.abspath(str(a)) == os.path.abspath(str(b))


def is_valid_slug(slug: str) -> bool:
    if not slug or slug.startswith("."):
        return False
    if "/" in slug or "\\" in slug or ".." in slug:
        return False
    return True


def scan_all(vault_str: str) -> dict:
    vault_dir = expand_path(vault_str)
    records = {}
    harness_status = []

    def ensure_rec(slug: str, md_file: Path):
        if slug not in records:
            meta = parse_frontmatter(md_file)
            records[slug] = {
                "slug": slug,
                "name": meta["name"],
                "desc": meta["desc"],
                "cat": classify_slug(slug),
                "inVault": False,
                "vaultHash": None,
                "vaultMtime": None,
                "copies": [],
                "linkedIn": [],
                "foundIn": [],
            }
        return records[slug]

    # 1. Scan Vault itself if it exists
    if vault_dir.exists():
        try:
            for entry in sorted(vault_dir.iterdir(), key=lambda p: p.name.lower()):
                if entry.name.startswith(".") or entry.name in IGNORE_NAMES:
                    continue
                if entry.is_dir() and not entry.is_symlink():
                    md = find_skill_md(entry)
                    if md:
                        rec = ensure_rec(entry.name, md)
                        rec["inVault"] = True
                        rec["vaultHash"] = hash_skill_dir(entry)
                        rec["vaultMtime"] = dir_mtime_label(entry)
        except PermissionError:
            pass

    # 2. Scan each Harness directory
    for h in HARNESSES:
        h_dir = expand_path(h["dir"])
        accessible = True
        count = 0
        is_vault_host = os.path.abspath(str(h_dir)) == os.path.abspath(str(vault_dir))
        if h_dir.exists():
            try:
                entries = sorted(h_dir.iterdir(), key=lambda p: p.name.lower())
            except PermissionError:
                accessible = False
                entries = []
            for entry in entries:
                if entry.name.startswith(".") or entry.name in IGNORE_NAMES:
                    continue
                try:
                    is_sym = entry.is_symlink()
                    is_dir = entry.is_dir()
                except PermissionError:
                    continue
                if not is_dir:
                    continue
                md = find_skill_md(entry)
                if not md:
                    continue
                count += 1
                slug = entry.name
                rec = ensure_rec(slug, md)
                rec["foundIn"].append(h["id"])

                vault_target = vault_dir / slug
                links_to_vault = is_vault_host or (is_sym and vault_target.exists() and same_real_path(entry, vault_target))

                if links_to_vault:
                    rec["inVault"] = True
                    if h["id"] not in rec["linkedIn"]:
                        rec["linkedIn"].append(h["id"])

                rec["copies"].append({
                    "sourceId": h["id"],
                    "sourceName": h["name"],
                    "path": compact_home(entry),
                    "isSymlink": is_sym,
                    "linksToVault": links_to_vault,
                    "hash": hash_skill_dir(entry),
                    "mtime": dir_mtime_label(entry),
                })
        harness_status.append({
            **h,
            "dir": compact_home(h_dir),
            "isVaultHost": is_vault_host,
            "accessible": accessible,
            "exists": h_dir.exists(),
            "count": count,
        })

    # 3. Finalize conflict & version list for each skill
    items = []
    for slug in sorted(records.keys(), key=lambda s: s.lower()):
        rec = records[slug]
        version_map = {}
        versions = []

        if rec["inVault"] and rec["vaultHash"]:
            v_opt = {
                "src": "vault",
                "label": f"统一库现有版 ({rec['vaultMtime']})",
                "hash": rec["vaultHash"],
                "mtime": rec["vaultMtime"] or "",
            }
            version_map[rec["vaultHash"]] = v_opt
            versions.append(v_opt)

        for cp in rec["copies"]:
            if cp["linksToVault"]:
                continue
            if cp["hash"] not in version_map:
                v_opt = {
                    "src": cp["sourceId"],
                    "label": f"{cp['sourceName']} 版 ({cp['mtime']})",
                    "hash": cp["hash"],
                    "mtime": cp["mtime"] or "",
                }
                version_map[cp["hash"]] = v_opt
                versions.append(v_opt)

        conflict = len(versions) > 1
        chosen = "vault" if rec["inVault"] else (rec["copies"][0]["sourceId"] if rec["copies"] else "vault")
        if versions:
            newest = sorted(versions, key=lambda v: v["mtime"], reverse=True)[0]
            chosen = newest["src"]

        items.append({
            "slug": rec["slug"],
            "name": rec["name"],
            "desc": rec["desc"],
            "cat": rec["cat"],
            "inVault": rec["inVault"],
            "managed": rec["inVault"],
            "linkedIn": rec["linkedIn"],
            "foundIn": rec["foundIn"],
            "conflict": conflict,
            "versions": versions,
            "chosen": chosen,
        })

    return {
        "vault": compact_home(vault_dir),
        "harnesses": harness_status,
        "items": items,
    }


def plan_or_apply(payload: dict) -> dict:
    vault_str = payload.get("vault") or "~/.agents/skills"
    dry_run = bool(payload.get("dryRun", True))
    req_items = payload.get("items") or []

    vault_dir = expand_path(vault_str)
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_root = vault_dir.parent / ".skillhub-backups" / ts

    commands = []
    stats = {"moved": 0, "linked": 0, "unlinked": 0, "backedUp": 0, "restored": 0}
    errors = []

    harness_dirs = {h["id"]: expand_path(h["dir"]) for h in HARNESSES}

    def record_cmd(cmd_str: str):
        commands.append(cmd_str)

    if not vault_dir.exists():
        record_cmd(f"mkdir -p {compact_home(vault_dir)}")
        if not dry_run:
            vault_dir.mkdir(parents=True, exist_ok=True)

    def backup_path(src_path: Path, tag: str):
        dst_bak = backup_root / f"{tag}__{src_path.name}"
        record_cmd(f"mv {compact_home(src_path)} {compact_home(dst_bak)}  # 自动备份")
        stats["backedUp"] += 1
        if not dry_run:
            backup_root.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src_path), str(dst_bak))

    for item in req_items:
        slug = str(item.get("slug", "")).strip()
        if not is_valid_slug(slug):
            continue

        managed = bool(item.get("managed", False))
        targets = item.get("targets") or {}
        chosen = item.get("chosen") or ""
        vault_skill = vault_dir / slug

        try:
            if managed:
                # Step A: Ensure vault_skill contains the chosen physical skill directory
                chosen_src_path = None
                if chosen == "vault" and vault_skill.exists() and not vault_skill.is_symlink():
                    chosen_src_path = vault_skill
                elif chosen in harness_dirs:
                    cand = harness_dirs[chosen] / slug
                    if cand.exists() and not (cand.is_symlink() and vault_skill.exists() and same_real_path(cand, vault_skill)):
                        chosen_src_path = cand

                if chosen_src_path is None:
                    if vault_skill.exists() and not vault_skill.is_symlink():
                        chosen_src_path = vault_skill
                    else:
                        for hid, hdir in harness_dirs.items():
                            cand = hdir / slug
                            if cand.exists():
                                chosen_src_path = cand
                                break

                if chosen_src_path is None:
                    continue

                moved_away_abs = None
                if os.path.abspath(str(chosen_src_path)) != os.path.abspath(str(vault_skill)):
                    if vault_skill.exists() or vault_skill.is_symlink():
                        if vault_skill.is_symlink():
                            record_cmd(f"rm {compact_home(vault_skill)}")
                            if not dry_run:
                                vault_skill.unlink()
                        else:
                            backup_path(vault_skill, "vault")

                    moved_away_abs = os.path.abspath(str(chosen_src_path))
                    if chosen_src_path.is_symlink():
                        real_src = chosen_src_path.resolve()
                        record_cmd(f"cp -R {compact_home(real_src)} {compact_home(vault_skill)}")
                        record_cmd(f"rm {compact_home(chosen_src_path)}")
                        stats["moved"] += 1
                        if not dry_run:
                            shutil.copytree(str(real_src), str(vault_skill))
                            chosen_src_path.unlink()
                    else:
                        record_cmd(f"mv {compact_home(chosen_src_path)} {compact_home(vault_skill)}")
                        stats["moved"] += 1
                        if not dry_run:
                            vault_dir.mkdir(parents=True, exist_ok=True)
                            shutil.move(str(chosen_src_path), str(vault_skill))

                # Step B: Reconcile symlinks across all harnesses
                for h in HARNESSES:
                    hid = h["id"]
                    hdir = harness_dirs[hid]
                    h_skill = hdir / slug
                    want_link = bool(targets.get(hid, False))

                    if os.path.abspath(str(hdir)) == os.path.abspath(str(vault_dir)):
                        continue

                    was_just_moved = dry_run and (moved_away_abs == os.path.abspath(str(h_skill)))
                    exists_lex = False if was_just_moved else (h_skill.exists() or h_skill.is_symlink())
                    is_sym = False if was_just_moved else h_skill.is_symlink()
                    already_linked = is_sym and (
                        (vault_skill.exists() and same_real_path(h_skill, vault_skill))
                        or os.path.abspath(os.path.realpath(str(h_skill))) == os.path.abspath(str(vault_skill))
                    )

                    if want_link:
                        if already_linked:
                            continue
                        if exists_lex:
                            if is_sym:
                                record_cmd(f"rm {compact_home(h_skill)}")
                                if not dry_run:
                                    h_skill.unlink()
                            else:
                                backup_path(h_skill, hid)
                        record_cmd(f"ln -s {compact_home(vault_skill)} {compact_home(h_skill)}")
                        stats["linked"] += 1
                        if not dry_run:
                            hdir.mkdir(parents=True, exist_ok=True)
                            os.symlink(str(vault_skill), str(h_skill))
                    else:
                        if already_linked:
                            record_cmd(f"rm {compact_home(h_skill)}  # 取消软链")
                            stats["unlinked"] += 1
                            if not dry_run:
                                h_skill.unlink()
                        elif exists_lex and not is_sym:
                            backup_path(h_skill, hid)

            else:
                if vault_skill.exists() and not vault_skill.is_symlink():
                    linked_harnesses = []
                    for h in HARNESSES:
                        hdir = harness_dirs[h["id"]]
                        if os.path.abspath(str(hdir)) == os.path.abspath(str(vault_dir)):
                            continue
                        h_skill = hdir / slug
                        if h_skill.is_symlink() and same_real_path(h_skill, vault_skill):
                            linked_harnesses.append((h["id"], h_skill))

                    if linked_harnesses:
                        for idx, (hid, h_skill) in enumerate(linked_harnesses):
                            record_cmd(f"rm {compact_home(h_skill)}")
                            if idx == len(linked_harnesses) - 1:
                                record_cmd(f"mv {compact_home(vault_skill)} {compact_home(h_skill)}  # 还原独立目录")
                            else:
                                record_cmd(f"cp -R {compact_home(vault_skill)} {compact_home(h_skill)}  # 还原独立目录")
                            stats["restored"] += 1
                            if not dry_run:
                                h_skill.unlink()
                                if idx == len(linked_harnesses) - 1:
                                    shutil.move(str(vault_skill), str(h_skill))
                                else:
                                    shutil.copytree(str(vault_skill), str(h_skill))

        except PermissionError as e:
            errors.append(f"{slug}: 权限受限 ({e})")
        except Exception as e:
            errors.append(f"{slug}: {e}")

    if not dry_run:
        save_config({"vault": compact_home(vault_dir)})

    return {
        "ok": len(errors) == 0,
        "dryRun": dry_run,
        "vault": compact_home(vault_dir),
        "backupDir": compact_home(backup_root) if stats["backedUp"] > 0 else None,
        "stats": stats,
        "commands": commands,
        "errors": errors,
    }


STATIC_ROUTES = {
    "/scan.html": ("scan.html", "text/html; charset=utf-8"),
    "/config.html": ("config.html", "text/html; charset=utf-8"),
    "/organize.html": ("organize.html", "text/html; charset=utf-8"),
    "/apply.html": ("apply.html", "text/html; charset=utf-8"),
    "/assets/style.css": ("assets/style.css", "text/css; charset=utf-8"),
    "/assets/app.js": ("assets/app.js", "application/javascript; charset=utf-8"),
}


class SkillHubHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send_json(self, data: dict, status: int = 200):
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            self.send_response(302)
            self.send_header("Location", "/scan.html")
            self.end_headers()
            return

        if parsed.path in STATIC_ROUTES:
            rel_file, mime = STATIC_ROUTES[parsed.path]
            fp = APP_DIR / rel_file
            if not fp.exists():
                self.send_error(404, f"{rel_file} not found")
                return
            raw = fp.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)
            return

        if parsed.path == "/api/scan":
            qs = urllib.parse.parse_qs(parsed.query)
            cfg = load_saved_config()
            vault = (qs.get("vault") or [cfg.get("vault", "~/.agents/skills")])[0]
            data = scan_all(vault)
            self._send_json(data)
            return

        self.send_error(404, "Not Found")

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/apply":
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
            try:
                payload = json.loads(body)
            except Exception as e:
                self._send_json({"ok": False, "errors": [f"Invalid JSON: {e}"]}, status=400)
                return
            res = plan_or_apply(payload)
            self._send_json(res)
            return

        self.send_error(404, "Not Found")


def pick_free_port(preferred: int = 18765) -> int:
    for port in (preferred, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    return preferred


def main():
    parser = argparse.ArgumentParser(description="SkillHub — Local Global Skill Manager")
    parser.add_argument("--port", type=int, default=18765, help="Local port (default: 18765)")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open browser")
    parser.add_argument("--version", action="version", version=f"SkillHub {__version__}")
    args = parser.parse_args()

    port = pick_free_port(args.port)
    url = f"http://127.0.0.1:{port}"
    server = ThreadingHTTPServer(("127.0.0.1", port), SkillHubHandler)

    print(f"\n  ✦ SkillHub v{__version__} 已启动: {url}")
    print("  ✦ 按 Ctrl+C 即可停止服务\n")

    if not args.no_browser:
        threading.Timer(0.25, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n  已退出 SkillHub。")
        server.server_close()
        sys.exit(0)


if __name__ == "__main__":
    main()
