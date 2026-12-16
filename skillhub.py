#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SkillHub — Zero-dependency local web manager for AI agent skills.
Core Modules:
  1. 技能库初始化 (4-step discovery & symlink import wizard)
  2. 我的技能库   (Lifecycle CRUD, online SKILL.md editor, archive/folder upgrade,
                  isolated ~/.skillhub/backups/*.tar.gz snapshots & dual-mode delete)
"""

import argparse
import base64
import datetime
import hashlib
import io
import json
import os
import re
import shutil
import socket
import sys
import tarfile
import tempfile
import threading
import urllib.parse
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

__version__ = "2.0.0"

APP_DIR = Path(__file__).resolve().parent
SKILLHUB_HOME = Path.home() / ".skillhub"
MAX_SNAPSHOTS_PER_SKILL = 15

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


# ---------------------------------------------------------------------------
# Configuration & Path Helpers
# ---------------------------------------------------------------------------

def _config_file() -> Path:
    return SKILLHUB_HOME / "state.json"


def _backups_dir() -> Path:
    return SKILLHUB_HOME / "backups"


def _trash_dir() -> Path:
    return SKILLHUB_HOME / "trash"


def load_saved_config() -> dict:
    cf = _config_file()
    legacy = APP_DIR / ".skillhub_state.json"
    for cand in (cf, legacy):
        if cand.exists():
            try:
                return json.loads(cand.read_text(encoding="utf-8"))
            except Exception:
                pass
    return {"vault": "~/.gemini/config/skills"}


def save_config(cfg: dict) -> None:
    try:
        cf = _config_file()
        cf.parent.mkdir(parents=True, exist_ok=True)
        cf.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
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


def is_valid_slug(slug: str) -> bool:
    if not slug or slug.startswith("."):
        return False
    if "/" in slug or "\\" in slug or ".." in slug:
        return False
    return bool(re.match(r"^[A-Za-z0-9._-]+$", slug))


def same_real_path(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except Exception:
        return os.path.abspath(str(a)) == os.path.abspath(str(b))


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


# ---------------------------------------------------------------------------
# Isolated .tar.gz Snapshot & Trash Engine (100% outside all Agent trees)
# ---------------------------------------------------------------------------

def _pack_dir_to_targz(src_dir: Path, tar_path: Path) -> None:
    tar_path.parent.mkdir(parents=True, exist_ok=True)
    real_root = src_dir.resolve()
    with tarfile.open(tar_path, "w:gz") as tf:
        for dirpath, dirnames, filenames in os.walk(real_root):
            dirnames[:] = sorted(d for d in dirnames if d not in IGNORE_NAMES)
            for fn in sorted(filenames):
                if fn == ".DS_Store" or fn in IGNORE_NAMES:
                    continue
                fp = Path(dirpath) / fn
                arcname = str(fp.relative_to(real_root))
                tf.add(str(fp), arcname=arcname, recursive=False)


def _safe_extract_targz(tar_path: Path, dst_dir: Path) -> None:
    """Extract tar.gz into dst_dir cleanly, guarding against path traversal."""
    tmp_extract = Path(tempfile.mkdtemp(prefix="sh_extract_"))
    try:
        with tarfile.open(tar_path, "r:gz") as tf:
            for member in tf.getmembers():
                if member.issym() or member.islnk():
                    continue
                norm = os.path.normpath(member.name)
                if norm.startswith("..") or os.path.isabs(norm):
                    raise ValueError(f"Unsafe archive member path: {member.name}")
                target_p = (tmp_extract / norm).resolve()
                if not str(target_p).startswith(str(tmp_extract.resolve())):
                    raise ValueError(f"Path traversal blocked: {member.name}")
                tf.extract(member, path=str(tmp_extract), filter="data")

        if dst_dir.exists():
            shutil.rmtree(dst_dir)
        dst_dir.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(tmp_extract), str(dst_dir))
    finally:
        if tmp_extract.exists():
            shutil.rmtree(tmp_extract, ignore_errors=True)


def create_skill_snapshot(src_dir: Path, slug: str, note: str) -> dict:
    """Create an isolated .tar.gz snapshot under ~/.skillhub/backups/<slug>/."""
    sdir = _backups_dir() / slug
    sdir.mkdir(parents=True, exist_ok=True)
    idx_file = sdir / "index.json"
    entries = []
    if idx_file.exists():
        try:
            entries = json.loads(idx_file.read_text(encoding="utf-8"))
        except Exception:
            entries = []

    now = datetime.datetime.now()
    snap_id = now.strftime("%Y%m%d-%H%M%S-%f")[:19]
    tar_path = sdir / f"{snap_id}.tar.gz"
    sha = hash_skill_dir(src_dir)
    _pack_dir_to_targz(src_dir, tar_path)

    rec = {
        "id": snap_id,
        "createdAt": now.strftime("%Y-%m-%d %H:%M:%S"),
        "note": note,
        "hash": sha,
        "archive": tar_path.name,
    }
    entries.insert(0, rec)

    # Prune beyond MAX_SNAPSHOTS_PER_SKILL
    while len(entries) > MAX_SNAPSHOTS_PER_SKILL:
        old = entries.pop()
        old_tar = sdir / old.get("archive", "")
        if old_tar.exists():
            old_tar.unlink()

    idx_file.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")
    return rec


def list_skill_snapshots(slug: str) -> list:
    idx_file = _backups_dir() / slug / "index.json"
    if not idx_file.exists():
        return []
    try:
        entries = json.loads(idx_file.read_text(encoding="utf-8"))
        sdir = _backups_dir() / slug
        return [e for e in entries if (sdir / e.get("archive", "")).exists()]
    except Exception:
        return []


def archive_to_trash(src_dir: Path, slug: str) -> dict:
    tdir = _trash_dir()
    tdir.mkdir(parents=True, exist_ok=True)
    idx_file = tdir / "index.json"
    entries = []
    if idx_file.exists():
        try:
            entries = json.loads(idx_file.read_text(encoding="utf-8"))
        except Exception:
            entries = []

    now = datetime.datetime.now()
    trash_id = f"{now.strftime('%Y%m%d-%H%M%S')}__{slug}"
    tar_path = tdir / f"{trash_id}.tar.gz"
    meta = parse_frontmatter(find_skill_md(src_dir)) if find_skill_md(src_dir) else {"name": slug, "desc": ""}
    _pack_dir_to_targz(src_dir, tar_path)

    rec = {
        "id": trash_id,
        "slug": slug,
        "desc": meta.get("desc", ""),
        "deletedAt": now.strftime("%Y-%m-%d %H:%M:%S"),
        "archive": tar_path.name,
    }
    entries.insert(0, rec)
    idx_file.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")
    return rec


def list_trash() -> list:
    tdir = _trash_dir()
    idx_file = tdir / "index.json"
    if not idx_file.exists():
        return []
    try:
        entries = json.loads(idx_file.read_text(encoding="utf-8"))
        return [e for e in entries if (tdir / e.get("archive", "")).exists()]
    except Exception:
        return []


# ---------------------------------------------------------------------------
# Module 1: Initialization & Discovery Wizard (scan_all & plan_or_apply)
# ---------------------------------------------------------------------------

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

    items = []
    for slug in sorted(records.keys(), key=lambda s: s.lower()):
        rec = records[slug]
        version_map = {}
        versions = []

        if rec["inVault"] and rec["vaultHash"]:
            v_opt = {
                "src": "vault",
                "label": f"技能库现有版 ({rec['vaultMtime']})",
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

    vault_overview = list_vault_skills(vault_str)
    vault_count = len(vault_overview["skills"])
    broken_count = sum(1 for s in vault_overview["skills"] if s["hasBroken"])
    scattered_count = sum(1 for x in items if not x["inVault"])

    return {
        "vault": compact_home(vault_dir),
        "harnesses": harness_status,
        "items": items,
        "summary": {
            "vaultCount": vault_count,
            "scatteredCount": scattered_count,
            "brokenCount": broken_count,
            "trashCount": len(vault_overview["trash"]),
        },
    }


def plan_or_apply(payload: dict) -> dict:
    vault_str = payload.get("vault") or "~/.gemini/config/skills"
    dry_run = bool(payload.get("dryRun", True))
    req_items = payload.get("items") or []

    vault_dir = expand_path(vault_str)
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

    def snapshot_and_remove_dir(src_path: Path, slug: str, tag: str):
        snap_dest = compact_home(_backups_dir() / slug / "<timestamp>.tar.gz")
        record_cmd(f"tar -czf {snap_dest} -C {compact_home(src_path)} . && rm -rf {compact_home(src_path)}  # 封存隔离快照 ({tag})")
        stats["backedUp"] += 1
        if not dry_run:
            create_skill_snapshot(src_path, slug, f"初始化导入时归档 ({tag} 副本)")
            shutil.rmtree(src_path)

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
                            snapshot_and_remove_dir(vault_skill, slug, "vault")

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
                                snapshot_and_remove_dir(h_skill, slug, hid)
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
                            snapshot_and_remove_dir(h_skill, slug, hid)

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
        "backupDir": compact_home(_backups_dir()) if stats["backedUp"] > 0 else None,
        "stats": stats,
        "commands": commands,
        "errors": errors,
    }


# ---------------------------------------------------------------------------
# Module 2: Unified Vault Lifecycle Manager (CRUD / Upgrade / Rollback / Links)
# ---------------------------------------------------------------------------

def _inspect_skill_links(vault_dir: Path, slug: str) -> dict:
    vault_skill = vault_dir / slug
    links = {}
    for h in HARNESSES:
        hdir = expand_path(h["dir"])
        h_skill = hdir / slug
        if os.path.abspath(str(hdir)) == os.path.abspath(str(vault_dir)):
            links[h["id"]] = "host"
            continue
        try:
            is_sym = h_skill.is_symlink()
            exists = h_skill.exists()
        except PermissionError:
            links[h["id"]] = "off"
            continue

        if is_sym:
            if exists and same_real_path(h_skill, vault_skill):
                links[h["id"]] = "ok"
            else:
                links[h["id"]] = "broken"
        elif exists:
            # Independent unlinked physical folder sitting at the same slug
            links[h["id"]] = "shadow"
        else:
            links[h["id"]] = "off"
    return links


def _list_skill_files(skill_dir: Path) -> list:
    out = []
    real_root = skill_dir.resolve()
    for dirpath, dirnames, filenames in os.walk(real_root):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORE_NAMES)
        for fn in sorted(filenames):
            if fn == ".DS_Store" or fn in IGNORE_NAMES:
                continue
            fp = Path(dirpath) / fn
            try:
                sz = fp.stat().st_size
            except Exception:
                sz = 0
            out.append({"path": str(fp.relative_to(real_root)), "size": sz})
    return out


def list_vault_skills(vault_str: str) -> dict:
    vault_dir = expand_path(vault_str)
    skills = []
    if vault_dir.exists():
        try:
            entries = sorted(vault_dir.iterdir(), key=lambda p: p.name.lower())
        except PermissionError:
            entries = []
        for entry in entries:
            if entry.name.startswith(".") or entry.name in IGNORE_NAMES:
                continue
            if not entry.is_dir() or entry.is_symlink():
                continue
            md = find_skill_md(entry)
            if not md:
                continue
            slug = entry.name
            meta = parse_frontmatter(md)
            links = _inspect_skill_links(vault_dir, slug)
            has_broken = any(v in ("broken", "shadow") for v in links.values())
            snaps = list_skill_snapshots(slug)
            files = _list_skill_files(entry)
            skills.append({
                "slug": slug,
                "name": meta["name"],
                "desc": meta["desc"],
                "updatedAt": dir_mtime_label(entry),
                "links": links,
                "hasBroken": has_broken,
                "fileCount": len(files),
                "snapshotCount": len(snaps),
            })

    harnesses_out = []
    for h in HARNESSES:
        hdir = expand_path(h["dir"])
        harnesses_out.append({
            **h,
            "dir": compact_home(hdir),
            "isVaultHost": os.path.abspath(str(hdir)) == os.path.abspath(str(vault_dir)),
        })

    return {
        "vault": compact_home(vault_dir),
        "backupHome": compact_home(_backups_dir()),
        "harnesses": harnesses_out,
        "skills": skills,
        "trash": list_trash(),
    }


def get_vault_skill_detail(vault_str: str, slug: str) -> dict:
    if not is_valid_slug(slug):
        return {"ok": False, "error": "非法的 Skill 名称"}
    vault_dir = expand_path(vault_str)
    skill_dir = vault_dir / slug
    if not skill_dir.exists() or not skill_dir.is_dir():
        return {"ok": False, "error": f"统一库中不存在 {slug}"}
    md = find_skill_md(skill_dir)
    if not md:
        return {"ok": False, "error": f"{slug} 缺少 SKILL.md"}

    meta = parse_frontmatter(md)
    content = md.read_text(encoding="utf-8", errors="ignore")
    links = _inspect_skill_links(vault_dir, slug)

    harnesses_out = []
    for h in HARNESSES:
        hdir = expand_path(h["dir"])
        harnesses_out.append({
            **h,
            "dir": compact_home(hdir),
            "isVaultHost": os.path.abspath(str(hdir)) == os.path.abspath(str(vault_dir)),
        })

    return {
        "ok": True,
        "vault": compact_home(vault_dir),
        "backupHome": compact_home(_backups_dir()),
        "harnesses": harnesses_out,
        "skill": {
            "slug": slug,
            "name": meta["name"],
            "desc": meta["desc"],
            "mdFilename": md.name,
            "mdContent": content,
            "updatedAt": dir_mtime_label(skill_dir),
            "links": links,
            "files": _list_skill_files(skill_dir),
            "history": list_skill_snapshots(slug),
        },
    }


def vault_create_skill(payload: dict) -> dict:
    vault_str = payload.get("vault") or load_saved_config().get("vault", "~/.gemini/config/skills")
    slug = str(payload.get("slug", "")).strip()
    desc = str(payload.get("desc", "")).strip() or "自定义全局 Skill"
    content = payload.get("content")
    targets = payload.get("targets")

    if not is_valid_slug(slug):
        return {"ok": False, "error": "目录名仅支持字母、数字、连字符、下划线或点，且不能以点开头"}

    vault_dir = expand_path(vault_str)
    skill_dir = vault_dir / slug
    if skill_dir.exists() or skill_dir.is_symlink():
        return {"ok": False, "error": f"统一库中已存在同名 Skill: {slug}"}

    skill_dir.mkdir(parents=True, exist_ok=True)
    if not content:
        content = f"---\nname: {slug}\ndescription: {desc}\n---\n\n# {slug}\n\n在此编写该 Skill 的执行规范与步骤...\n"
    (skill_dir / "SKILL.md").write_text(content, encoding="utf-8")

    for h in HARNESSES:
        hid = h["id"]
        want = targets.get(hid, h["defaultOn"]) if isinstance(targets, dict) else h["defaultOn"]
        if not want:
            continue
        hdir = expand_path(h["dir"])
        if os.path.abspath(str(hdir)) == os.path.abspath(str(vault_dir)):
            continue
        h_skill = hdir / slug
        if not h_skill.exists() and not h_skill.is_symlink():
            hdir.mkdir(parents=True, exist_ok=True)
            os.symlink(str(skill_dir), str(h_skill))

    save_config({"vault": compact_home(vault_dir)})
    return {"ok": True, "slug": slug}


def vault_save_md(payload: dict) -> dict:
    vault_str = payload.get("vault") or load_saved_config().get("vault", "~/.gemini/config/skills")
    slug = str(payload.get("slug", "")).strip()
    content = payload.get("content")
    note = str(payload.get("note", "")).strip() or "在线编辑保存前快照"

    if not is_valid_slug(slug) or not isinstance(content, str):
        return {"ok": False, "error": "参数无效"}

    vault_dir = expand_path(vault_str)
    skill_dir = vault_dir / slug
    if not skill_dir.exists():
        return {"ok": False, "error": f"找不到 {slug}"}

    md = find_skill_md(skill_dir) or (skill_dir / "SKILL.md")
    old_text = md.read_text(encoding="utf-8", errors="ignore") if md.exists() else ""
    if old_text != content:
        create_skill_snapshot(skill_dir, slug, note)
        md.write_text(content, encoding="utf-8")

    return get_vault_skill_detail(vault_str, slug)


def _locate_skill_root_in_extracted(root: Path) -> Path:
    """If an archive wrapped the skill inside a single top-level folder, unwrap it."""
    if find_skill_md(root):
        return root
    subdirs = [p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".") and p.name != "__MACOSX"]
    if len(subdirs) == 1 and find_skill_md(subdirs[0]):
        return subdirs[0]
    raise ValueError("导入的内容中未找到 SKILL.md 文件")


def _extract_uploaded_or_local_source(source_path_str: str = "", filename: str = "", b64_data: str = "") -> Path:
    """Extract source into a fresh temp staging directory and validate SKILL.md exists."""
    stage_parent = Path(tempfile.mkdtemp(prefix="sh_upgrade_"))
    stage_dir = stage_parent / "staged"
    stage_dir.mkdir(parents=True, exist_ok=True)

    try:
        if b64_data:
            raw = base64.b64decode(b64_data)
            lower_fn = (filename or "").lower()
            if lower_fn.endswith(".md"):
                (stage_dir / "SKILL.md").write_text(raw.decode("utf-8", errors="replace"), encoding="utf-8")
            elif lower_fn.endswith(".zip"):
                with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                    for info in zf.infolist():
                        norm = os.path.normpath(info.filename)
                        if norm.startswith("..") or os.path.isabs(norm):
                            raise ValueError("压缩包包含越界路径")
                        if norm.startswith("__MACOSX"):
                            continue
                        target_p = (stage_dir / norm).resolve()
                        if not str(target_p).startswith(str(stage_dir.resolve())):
                            raise ValueError("压缩包路径越界")
                        if info.is_dir():
                            target_p.mkdir(parents=True, exist_ok=True)
                        else:
                            target_p.parent.mkdir(parents=True, exist_ok=True)
                            target_p.write_bytes(zf.read(info.filename))
            elif lower_fn.endswith((".tar.gz", ".tgz")):
                tmp_tar = stage_parent / "upload.tar.gz"
                tmp_tar.write_bytes(raw)
                _safe_extract_targz(tmp_tar, stage_dir)
            else:
                raise ValueError("仅支持 .zip、.tar.gz/.tgz 压缩包或 SKILL.md 文件")
        elif source_path_str:
            src = expand_path(source_path_str)
            if not src.exists():
                raise ValueError(f"本地路径不存在: {source_path_str}")
            if src.is_dir():
                shutil.rmtree(stage_dir)
                shutil.copytree(str(src.resolve()), str(stage_dir))
            elif src.is_file():
                lname = src.name.lower()
                if lname in ("skill.md",):
                    (stage_dir / "SKILL.md").write_bytes(src.read_bytes())
                elif lname.endswith(".zip"):
                    return _extract_uploaded_or_local_source("", src.name, base64.b64encode(src.read_bytes()).decode())
                elif lname.endswith((".tar.gz", ".tgz")):
                    _safe_extract_targz(src, stage_dir)
                else:
                    raise ValueError("本地文件仅支持目录、SKILL.md、.zip 或 .tar.gz")
        else:
            raise ValueError("请提供上传文件或本地目录路径")

        skill_root = _locate_skill_root_in_extracted(stage_dir)
        final_dir = Path(tempfile.mkdtemp(prefix="sh_ready_")) / "skill"
        shutil.copytree(str(skill_root), str(final_dir))
        return final_dir
    finally:
        shutil.rmtree(stage_parent, ignore_errors=True)


def vault_upgrade_skill(payload: dict) -> dict:
    vault_str = payload.get("vault") or load_saved_config().get("vault", "~/.gemini/config/skills")
    slug = str(payload.get("slug", "")).strip()
    source_path = str(payload.get("sourcePath", "")).strip()
    filename = str(payload.get("filename", "")).strip()
    b64_data = str(payload.get("base64Data", "")).strip()

    if not is_valid_slug(slug):
        return {"ok": False, "error": "非法的 Skill 名称"}

    vault_dir = expand_path(vault_str)
    skill_dir = vault_dir / slug
    if not skill_dir.exists():
        return {"ok": False, "error": f"统一库中不存在 {slug}"}

    ready_dir = None
    try:
        ready_dir = _extract_uploaded_or_local_source(source_path, filename, b64_data)
        create_skill_snapshot(skill_dir, slug, f"外部覆盖升级前自动快照 ({filename or source_path})")
        shutil.rmtree(skill_dir)
        shutil.move(str(ready_dir), str(skill_dir))
    except Exception as e:
        return {"ok": False, "error": str(e)}
    finally:
        if ready_dir and ready_dir.parent.exists():
            shutil.rmtree(ready_dir.parent, ignore_errors=True)

    return get_vault_skill_detail(vault_str, slug)


def vault_rollback_skill(payload: dict) -> dict:
    vault_str = payload.get("vault") or load_saved_config().get("vault", "~/.gemini/config/skills")
    slug = str(payload.get("slug", "")).strip()
    snap_id = str(payload.get("snapshotId", "")).strip()

    if not is_valid_slug(slug) or not snap_id or "/" in snap_id or ".." in snap_id:
        return {"ok": False, "error": "参数非法"}

    vault_dir = expand_path(vault_str)
    skill_dir = vault_dir / slug
    tar_path = _backups_dir() / slug / f"{snap_id}.tar.gz"
    if not tar_path.exists():
        return {"ok": False, "error": f"找不到历史快照 {snap_id}"}

    if skill_dir.exists():
        create_skill_snapshot(skill_dir, slug, f"回滚至 {snap_id} 前自动保护快照")
    _safe_extract_targz(tar_path, skill_dir)
    return get_vault_skill_detail(vault_str, slug)


def vault_toggle_link(payload: dict) -> dict:
    vault_str = payload.get("vault") or load_saved_config().get("vault", "~/.gemini/config/skills")
    slug = str(payload.get("slug", "")).strip()
    hid = str(payload.get("harnessId", "")).strip()
    enable = payload.get("enable")  # bool or None (toggle)

    if not is_valid_slug(slug):
        return {"ok": False, "error": "非法 Skill 名称"}

    vault_dir = expand_path(vault_str)
    skill_dir = vault_dir / slug
    if not skill_dir.exists():
        return {"ok": False, "error": f"统一库中不存在 {slug}"}

    h_obj = next((h for h in HARNESSES if h["id"] == hid), None)
    if not h_obj:
        return {"ok": False, "error": f"未知工具 {hid}"}

    hdir = expand_path(h_obj["dir"])
    if os.path.abspath(str(hdir)) == os.path.abspath(str(vault_dir)):
        return {"ok": True, "links": _inspect_skill_links(vault_dir, slug)}

    h_skill = hdir / slug
    is_sym = h_skill.is_symlink()
    currently_ok = is_sym and h_skill.exists() and same_real_path(h_skill, skill_dir)
    target_on = (not currently_ok) if enable is None else bool(enable)

    if target_on:
        if h_skill.is_symlink():
            h_skill.unlink()
        elif h_skill.exists():
            create_skill_snapshot(h_skill, slug, f"挂载软链前归档 {h_obj['name']} 独立副本")
            shutil.rmtree(h_skill)
        hdir.mkdir(parents=True, exist_ok=True)
        os.symlink(str(skill_dir), str(h_skill))
    else:
        if h_skill.is_symlink():
            h_skill.unlink()

    return {"ok": True, "links": _inspect_skill_links(vault_dir, slug)}


def vault_repair_links(payload: dict) -> dict:
    vault_str = payload.get("vault") or load_saved_config().get("vault", "~/.gemini/config/skills")
    target_slug = str(payload.get("slug", "")).strip()
    vault_dir = expand_path(vault_str)
    repaired = 0

    if not vault_dir.exists():
        return {"ok": True, "repaired": 0}

    for entry in vault_dir.iterdir():
        if entry.name.startswith(".") or not entry.is_dir() or entry.is_symlink():
            continue
        if target_slug and entry.name != target_slug:
            continue
        if not find_skill_md(entry):
            continue
        slug = entry.name
        links = _inspect_skill_links(vault_dir, slug)
        for hid, st in links.items():
            if st in ("broken", "shadow"):
                vault_toggle_link({"vault": vault_str, "slug": slug, "harnessId": hid, "enable": True})
                repaired += 1

    return {"ok": True, "repaired": repaired}


def vault_delete_skill(payload: dict) -> dict:
    vault_str = payload.get("vault") or load_saved_config().get("vault", "~/.gemini/config/skills")
    slug = str(payload.get("slug", "")).strip()
    mode = str(payload.get("mode", "trash")).strip()  # "trash" | "unmanage"

    if not is_valid_slug(slug):
        return {"ok": False, "error": "非法 Skill 名称"}

    vault_dir = expand_path(vault_str)
    skill_dir = vault_dir / slug
    if not skill_dir.exists():
        return {"ok": False, "error": f"统一库中不存在 {slug}"}

    linked_targets = []
    for h in HARNESSES:
        hdir = expand_path(h["dir"])
        if os.path.abspath(str(hdir)) == os.path.abspath(str(vault_dir)):
            continue
        h_skill = hdir / slug
        if h_skill.is_symlink():
            # Clean any symlink at this slug pointing to vault (or broken)
            if not h_skill.exists() or same_real_path(h_skill, skill_dir):
                linked_targets.append((h["id"], h_skill))

    if mode == "unmanage":
        for _, h_skill in linked_targets:
            h_skill.unlink()
            shutil.copytree(str(skill_dir), str(h_skill))
        create_skill_snapshot(skill_dir, slug, "解除统一纳管时自动留档")
        shutil.rmtree(skill_dir)
        return {"ok": True, "mode": "unmanage", "restoredCount": len(linked_targets)}
    else:
        for _, h_skill in linked_targets:
            h_skill.unlink()
        trash_rec = archive_to_trash(skill_dir, slug)
        shutil.rmtree(skill_dir)
        return {"ok": True, "mode": "trash", "trash": trash_rec, "cleanedLinks": len(linked_targets)}


def vault_restore_trash(payload: dict) -> dict:
    vault_str = payload.get("vault") or load_saved_config().get("vault", "~/.gemini/config/skills")
    trash_id = str(payload.get("trashId", "")).strip()
    if not trash_id or "/" in trash_id or ".." in trash_id:
        return {"ok": False, "error": "非法回收站记录 ID"}

    tdir = _trash_dir()
    idx_file = tdir / "index.json"
    entries = list_trash()
    rec = next((e for e in entries if e["id"] == trash_id), None)
    if not rec:
        return {"ok": False, "error": "找不到该回收站记录"}

    slug = rec["slug"]
    tar_path = tdir / rec["archive"]
    vault_dir = expand_path(vault_str)
    skill_dir = vault_dir / slug
    if skill_dir.exists():
        return {"ok": False, "error": f"统一库中已存在同名 {slug}，无法直接恢复"}

    _safe_extract_targz(tar_path, skill_dir)
    for h in HARNESSES:
        if not h["defaultOn"]:
            continue
        hdir = expand_path(h["dir"])
        if os.path.abspath(str(hdir)) == os.path.abspath(str(vault_dir)):
            continue
        h_skill = hdir / slug
        if not h_skill.exists() and not h_skill.is_symlink():
            hdir.mkdir(parents=True, exist_ok=True)
            os.symlink(str(skill_dir), str(h_skill))

    # Remove from trash after restore
    tar_path.unlink(missing_ok=True)
    rem = [e for e in entries if e["id"] != trash_id]
    idx_file.write_text(json.dumps(rem, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "slug": slug}


# ---------------------------------------------------------------------------
# HTTP Server & Routing
# ---------------------------------------------------------------------------

STATIC_ROUTES = {
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/vault.html": ("vault.html", "text/html; charset=utf-8"),
    "/vault-edit.html": ("vault-edit.html", "text/html; charset=utf-8"),
    "/scan.html": ("scan.html", "text/html; charset=utf-8"),
    "/config.html": ("config.html", "text/html; charset=utf-8"),
    "/organize.html": ("organize.html", "text/html; charset=utf-8"),
    "/apply.html": ("apply.html", "text/html; charset=utf-8"),
    "/assets/style.css": ("assets/style.css", "text/css; charset=utf-8"),
    "/assets/app.js": ("assets/app.js", "application/javascript; charset=utf-8"),
}

POST_HANDLERS = {
    "/api/apply": plan_or_apply,
    "/api/vault/create": vault_create_skill,
    "/api/vault/save": vault_save_md,
    "/api/vault/upgrade": vault_upgrade_skill,
    "/api/vault/rollback": vault_rollback_skill,
    "/api/vault/toggle-link": vault_toggle_link,
    "/api/vault/repair": vault_repair_links,
    "/api/vault/delete": vault_delete_skill,
    "/api/vault/restore-trash": vault_restore_trash,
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
        path_key = "/index.html" if parsed.path == "/" else parsed.path

        if path_key in STATIC_ROUTES:
            rel_file, mime = STATIC_ROUTES[path_key]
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

        qs = urllib.parse.parse_qs(parsed.query)
        default_vault = load_saved_config().get("vault", "~/.gemini/config/skills")
        vault = (qs.get("vault") or [default_vault])[0]

        if parsed.path == "/api/scan":
            self._send_json(scan_all(vault))
            return

        if parsed.path == "/api/vault/list":
            self._send_json(list_vault_skills(vault))
            return

        if parsed.path == "/api/vault/detail":
            slug = (qs.get("slug") or [""])[0]
            res = get_vault_skill_detail(vault, slug)
            self._send_json(res, status=200 if res.get("ok") else 404)
            return

        self.send_error(404, "Not Found")

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        handler = POST_HANDLERS.get(parsed.path)
        if not handler:
            self.send_error(404, "Not Found")
            return

        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
        try:
            payload = json.loads(body)
        except Exception as e:
            self._send_json({"ok": False, "error": f"Invalid JSON: {e}", "errors": [f"Invalid JSON: {e}"]}, status=400)
            return

        res = handler(payload)
        self._send_json(res, status=200 if res.get("ok", True) else 400)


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
