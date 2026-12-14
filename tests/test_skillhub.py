#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Automated self-verification suite for SkillHub v2.0.
Run with: python3 -m unittest discover -s tests -v
"""

import base64
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
import skillhub  # noqa: E402


class DummySocket:
    def __init__(self, req_bytes: bytes):
        self._r = io.BytesIO(req_bytes)
        self._w = io.BytesIO()

    def makefile(self, mode: str, *args, **kwargs):
        return self._r if "r" in mode else self._w

    def sendall(self, data: bytes):
        self._w.write(data)


def call_http(method: str, path: str, payload=None):
    body = b""
    headers = ["Host: 127.0.0.1"]
    if payload is not None:
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
        headers.append("Content-Type: application/json")
        headers.append(f"Content-Length: {len(body)}")
    head = f"{method} {path} HTTP/1.1\r\n" + "\r\n".join(headers) + "\r\n\r\n"
    sock = DummySocket(head.encode("utf-8") + body)
    skillhub.SkillHubHandler(sock, ("127.0.0.1", 55555), None)
    raw = sock._w.getvalue()
    head_part, _, body_part = raw.partition(b"\r\n\r\n")
    status_code = int(head_part.splitlines()[0].split()[1])
    return status_code, head_part.decode("utf-8", errors="replace"), body_part


class TestSkillHubV2(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="skillhub_ut2_"))
        self.orig_harnesses = [dict(h) for h in skillhub.HARNESSES]
        self.orig_home = skillhub.SKILLHUB_HOME

        skillhub.SKILLHUB_HOME = self.tmp / ".skillhub_isolated"
        self.claude_dir = self.tmp / "claude_skills"
        self.codex_dir = self.tmp / "codex_skills"
        self.agy_dir = self.tmp / "agy_skills"
        self.vault_dir = self.tmp / "vault_skills"

        skillhub.HARNESSES[:] = [
            {"id": "claude", "short": "C", "name": "Claude Code", "dir": str(self.claude_dir), "defaultOn": True},
            {"id": "codex", "short": "X", "name": "Codex", "dir": str(self.codex_dir), "defaultOn": True},
            {"id": "agy", "short": "A", "name": "Antigravity", "dir": str(self.agy_dir), "defaultOn": True},
        ]

    def tearDown(self):
        skillhub.HARNESSES[:] = self.orig_harnesses
        skillhub.SKILLHUB_HOME = self.orig_home
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _make_skill(self, base: Path, slug: str, content: str, filename: str = "SKILL.md"):
        d = base / slug
        d.mkdir(parents=True, exist_ok=True)
        (d / filename).write_text(content, encoding="utf-8")
        return d

    def test_frontmatter_and_slug_validation(self):
        s1 = self._make_skill(
            self.claude_dir,
            "folded-skill",
            "---\nname: folded-skill\ndescription: >-\n  Line one\n  line two.\n---\n# Body\n",
        )
        meta1 = skillhub.parse_frontmatter(s1 / "SKILL.md")
        self.assertEqual(meta1["name"], "folded-skill")
        self.assertEqual(meta1["desc"], "Line one line two.")

        self.assertFalse(skillhub.is_valid_slug(""))
        self.assertFalse(skillhub.is_valid_slug(".system"))
        self.assertFalse(skillhub.is_valid_slug("../escape"))
        self.assertFalse(skillhub.is_valid_slug("bad slug"))
        self.assertTrue(skillhub.is_valid_slug("bce-bls_v2.1"))

    def test_init_wizard_conflict_and_dryrun_parity(self):
        self._make_skill(self.claude_dir, "same-skill", "---\nname: same-skill\ndescription: ok\n---\n")
        self._make_skill(self.codex_dir, "same-skill", "---\nname: same-skill\ndescription: ok\n---\n")
        self._make_skill(self.claude_dir, "diff-skill", "---\nname: diff-skill\ndescription: v1\n---\n")
        self._make_skill(self.codex_dir, "diff-skill", "---\nname: diff-skill\ndescription: v2\n---\n")

        scan = skillhub.scan_all(str(self.vault_dir))
        by_slug = {it["slug"]: it for it in scan["items"]}
        self.assertFalse(by_slug["same-skill"]["conflict"])
        self.assertTrue(by_slug["diff-skill"]["conflict"])

        req = {
            "vault": str(self.vault_dir),
            "items": [
                {"slug": "same-skill", "managed": True, "chosen": "claude", "targets": {"claude": True, "codex": True, "agy": True}},
                {"slug": "diff-skill", "managed": True, "chosen": "codex", "targets": {"claude": True, "codex": True, "agy": False}},
            ],
        }
        dry = skillhub.plan_or_apply({**req, "dryRun": True})
        self.assertFalse(self.vault_dir.exists())

        real = skillhub.plan_or_apply({**req, "dryRun": False})
        self.assertTrue(real["ok"])
        self.assertEqual(dry["stats"], real["stats"])
        self.assertIn("v2", (self.claude_dir / "diff-skill" / "SKILL.md").read_text(encoding="utf-8"))

    def test_vault_equals_harness_directory(self):
        self._make_skill(self.claude_dir, "host-skill", "---\nname: host-skill\ndescription: hi\n---\n")
        res = skillhub.plan_or_apply({
            "vault": str(self.agy_dir),
            "dryRun": False,
            "items": [{"slug": "host-skill", "managed": True, "chosen": "claude", "targets": {"claude": True, "codex": True, "agy": True}}],
        })
        self.assertTrue(res["ok"])
        self.assertFalse((self.agy_dir / "host-skill").is_symlink())
        self.assertTrue((self.claude_dir / "host-skill").is_symlink())

    def test_vault_lifecycle_and_strict_targz_runtime_isolation(self):
        # 1. Create skill in vault
        c_code, _, c_body = call_http("POST", "/api/vault/create", {
            "vault": str(self.vault_dir),
            "slug": "ops-helper",
            "desc": "Initial v1",
            "targets": {"claude": True, "codex": True, "agy": False},
        })
        self.assertEqual(c_code, 200)
        self.assertTrue((self.claude_dir / "ops-helper").is_symlink())
        self.assertTrue((self.codex_dir / "ops-helper").is_symlink())
        self.assertFalse((self.agy_dir / "ops-helper").exists())

        # 2. Save online edit -> creates snapshot 1
        s_code, _, s_body = call_http("POST", "/api/vault/save", {
            "vault": str(self.vault_dir),
            "slug": "ops-helper",
            "content": "---\nname: ops-helper\ndescription: Edited v2\n---\n# Edited v2\n",
        })
        self.assertEqual(s_code, 200)
        self.assertIn("Edited v2", (self.claude_dir / "ops-helper" / "SKILL.md").read_text(encoding="utf-8"))

        # 3. Upgrade via uploaded .zip (wrapped in top-level folder) -> creates snapshot 2
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("ops-helper-v3/SKILL.md", "---\nname: ops-helper\ndescription: Zip v3\n---\n# V3\n")
            zf.writestr("ops-helper-v3/scripts/run.py", "print('v3')\n")
        b64_zip = base64.b64encode(buf.getvalue()).decode("ascii")

        u_code, _, u_body = call_http("POST", "/api/vault/upgrade", {
            "vault": str(self.vault_dir),
            "slug": "ops-helper",
            "filename": "ops-helper-v3.zip",
            "base64Data": b64_zip,
        })
        self.assertEqual(u_code, 200)
        detail = json.loads(u_body.decode("utf-8"))
        self.assertIn("Zip v3", (self.codex_dir / "ops-helper" / "SKILL.md").read_text(encoding="utf-8"))
        self.assertTrue((self.vault_dir / "ops-helper" / "scripts" / "run.py").exists())
        self.assertEqual(len(detail["skill"]["history"]), 2)

        # CRITICAL RUNTIME ISOLATION CHECK:
        # Walk SKILLHUB_HOME and Vault — ensure ONLY ONE loose SKILL.md exists (the active one in vault),
        # and ZERO loose SKILL.md files exist anywhere inside backups!
        loose_mds_in_backups = [
            p for p in skillhub.SKILLHUB_HOME.rglob("*")
            if p.name.lower() == "skill.md"
        ]
        self.assertEqual(loose_mds_in_backups, [], "Backups must NEVER contain loose SKILL.md files!")
        tar_files = list(skillhub.SKILLHUB_HOME.rglob("*.tar.gz"))
        self.assertEqual(len(tar_files), 2)

        # 4. Rollback to oldest snapshot (v1)
        oldest_snap = detail["skill"]["history"][-1]["id"]
        r_code, _, r_body = call_http("POST", "/api/vault/rollback", {
            "vault": str(self.vault_dir),
            "slug": "ops-helper",
            "snapshotId": oldest_snap,
        })
        self.assertEqual(r_code, 200)
        self.assertIn("Initial v1", (self.claude_dir / "ops-helper" / "SKILL.md").read_text(encoding="utf-8"))
        self.assertFalse((self.vault_dir / "ops-helper" / "scripts" / "run.py").exists())

        # 5. Delete to Trash -> cleans ALL symlinks (zero broken symlinks left behind!)
        d_code, _, d_body = call_http("POST", "/api/vault/delete", {
            "vault": str(self.vault_dir),
            "slug": "ops-helper",
            "mode": "trash",
        })
        self.assertEqual(d_code, 200)
        self.assertFalse((self.vault_dir / "ops-helper").exists())
        self.assertFalse((self.claude_dir / "ops-helper").is_symlink())
        self.assertFalse((self.codex_dir / "ops-helper").is_symlink())

        # Verify trash also contains zero loose SKILL.md
        loose_after_trash = [p for p in skillhub.SKILLHUB_HOME.rglob("*") if p.name.lower() == "skill.md"]
        self.assertEqual(loose_after_trash, [])

        # 6. Restore from Trash -> brings back skill & symlinks
        trash_id = json.loads(d_body.decode("utf-8"))["trash"]["id"]
        rt_code, _, _ = call_http("POST", "/api/vault/restore-trash", {
            "vault": str(self.vault_dir),
            "trashId": trash_id,
        })
        self.assertEqual(rt_code, 200)
        self.assertTrue((self.vault_dir / "ops-helper" / "SKILL.md").exists())
        self.assertTrue((self.claude_dir / "ops-helper").is_symlink())

        # 7. Delete with mode='unmanage' -> converts symlinks back to physical independent directories
        um_code, _, _ = call_http("POST", "/api/vault/delete", {
            "vault": str(self.vault_dir),
            "slug": "ops-helper",
            "mode": "unmanage",
        })
        self.assertEqual(um_code, 200)
        self.assertFalse((self.vault_dir / "ops-helper").exists())
        self.assertFalse((self.claude_dir / "ops-helper").is_symlink())
        self.assertTrue((self.claude_dir / "ops-helper" / "SKILL.md").exists())

    def test_broken_link_detection_and_one_click_repair(self):
        call_http("POST", "/api/vault/create", {
            "vault": str(self.vault_dir),
            "slug": "link-test",
            "desc": "Link health test",
            "targets": {"claude": True, "codex": False, "agy": False},
        })
        # Corrupt claude symlink externally
        (self.claude_dir / "link-test").unlink()
        os.symlink(str(self.tmp / "dead_target"), str(self.claude_dir / "link-test"))

        _, _, raw_list = call_http("GET", f"/api/vault/list?vault={self.vault_dir}")
        vlist = json.loads(raw_list.decode("utf-8"))
        self.assertTrue(vlist["skills"][0]["hasBroken"])
        self.assertEqual(vlist["skills"][0]["links"]["claude"], "broken")

        rep_code, _, rep_body = call_http("POST", "/api/vault/repair", {"vault": str(self.vault_dir)})
        self.assertEqual(rep_code, 200)
        self.assertEqual(json.loads(rep_body.decode("utf-8"))["repaired"], 1)

        _, _, raw_list2 = call_http("GET", f"/api/vault/list?vault={self.vault_dir}")
        vlist2 = json.loads(raw_list2.decode("utf-8"))
        self.assertFalse(vlist2["skills"][0]["hasBroken"])
        self.assertEqual(vlist2["skills"][0]["links"]["claude"], "ok")

    def test_zip_slip_path_traversal_rejected(self):
        call_http("POST", "/api/vault/create", {
            "vault": str(self.vault_dir),
            "slug": "safe-skill",
            "desc": "Safe",
        })
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("../../pwned.txt", "evil")
            zf.writestr("SKILL.md", "---\nname: safe-skill\n---\n")
        b64_evil = base64.b64encode(buf.getvalue()).decode("ascii")

        code, _, body = call_http("POST", "/api/vault/upgrade", {
            "vault": str(self.vault_dir),
            "slug": "safe-skill",
            "filename": "evil.zip",
            "base64Data": b64_evil,
        })
        self.assertEqual(code, 400)
        self.assertFalse(json.loads(body.decode("utf-8"))["ok"])

    def test_all_http_routes_and_js_syntax(self):
        pages = ("/", "/index.html", "/vault.html", "/vault-edit.html", "/scan.html", "/config.html", "/organize.html", "/apply.html")
        for route in pages + ("/assets/style.css", "/assets/app.js"):
            c, _, b = call_http("GET", route)
            self.assertEqual(c, 200, f"Route {route} returned {c}")
            self.assertGreater(len(b), 100)

        css_text = (REPO_ROOT / "assets" / "style.css").read_text(encoding="utf-8")
        self.assertNotIn("1fr 1fr", css_text, "Grid tracks must use minmax(0, 1fr) to prevent horizontal overflow")
        self.assertIn("minmax(0, 1fr)", css_text)
        org_html = (REPO_ROOT / "organize.html").read_text(encoding="utf-8")
        self.assertNotIn("white-space:nowrap", org_html)

        node = shutil.which("node")
        if not node:
            self.skipTest("node binary not found")

        js_targets = [("assets/app.js", (REPO_ROOT / "assets" / "app.js").read_text(encoding="utf-8"))]
        for html_name in ("index.html", "vault.html", "vault-edit.html", "scan.html", "config.html", "organize.html", "apply.html"):
            html = (REPO_ROOT / html_name).read_text(encoding="utf-8")
            blocks = re.findall(r"<script>(.*?)</script>", html, flags=re.DOTALL)
            self.assertGreaterEqual(len(blocks), 1, f"{html_name} missing inline script")
            for bi, blk in enumerate(blocks):
                js_targets.append((f"{html_name}#script{bi}", blk))

        for label, code in js_targets:
            js_file = self.tmp / "syntax_check.js"
            js_file.write_text(code, encoding="utf-8")
            proc = subprocess.run([node, "--check", str(js_file)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, f"JS syntax error in {label}: {proc.stderr}")


if __name__ == "__main__":
    unittest.main()
