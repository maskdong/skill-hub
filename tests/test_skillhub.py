#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Automated self-verification suite for SkillHub.
Run with: python3 -m unittest discover -s tests -v
"""

import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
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


class TestSkillHub(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="skillhub_ut_"))
        self.orig_harnesses = [dict(h) for h in skillhub.HARNESSES]
        self.orig_cfg_file = skillhub.CONFIG_FILE
        skillhub.CONFIG_FILE = self.tmp / ".state.json"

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
        skillhub.CONFIG_FILE = self.orig_cfg_file
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _make_skill(self, base: Path, slug: str, content: str, filename: str = "SKILL.md", extra_file=None):
        d = base / slug
        d.mkdir(parents=True, exist_ok=True)
        (d / filename).write_text(content, encoding="utf-8")
        if extra_file:
            (d / extra_file[0]).write_text(extra_file[1], encoding="utf-8")
        return d

    def test_frontmatter_parsing_variants(self):
        s1 = self._make_skill(
            self.claude_dir,
            "folded-skill",
            "---\nname: folded-skill\ndescription: >-\n  Line one\n  line two.\n---\n# Body\n",
        )
        meta1 = skillhub.parse_frontmatter(s1 / "SKILL.md")
        self.assertEqual(meta1["name"], "folded-skill")
        self.assertEqual(meta1["desc"], "Line one line two.")

        s2 = self._make_skill(self.claude_dir, "plain-skill", "# First Heading Desc\nDetails", filename="skill.md")
        md2 = skillhub.find_skill_md(s2)
        self.assertIsNotNone(md2)
        meta2 = skillhub.parse_frontmatter(md2)
        self.assertEqual(meta2["name"], "plain-skill")
        self.assertEqual(meta2["desc"], "First Heading Desc")

    def test_slug_security_validation(self):
        self.assertFalse(skillhub.is_valid_slug(""))
        self.assertFalse(skillhub.is_valid_slug(".system"))
        self.assertFalse(skillhub.is_valid_slug("../escape"))
        self.assertFalse(skillhub.is_valid_slug("a/b"))
        self.assertTrue(skillhub.is_valid_slug("bce-bls"))

    def test_conflict_detection_and_dryrun_parity(self):
        # Same content -> no conflict
        self._make_skill(self.claude_dir, "same-skill", "---\nname: same-skill\ndescription: ok\n---\n")
        self._make_skill(self.codex_dir, "same-skill", "---\nname: same-skill\ndescription: ok\n---\n")
        # Different content -> conflict
        self._make_skill(self.claude_dir, "diff-skill", "---\nname: diff-skill\ndescription: v1\n---\n")
        self._make_skill(self.codex_dir, "diff-skill", "---\nname: diff-skill\ndescription: v2\n---\n")
        # Ignore .system folder
        self._make_skill(self.claude_dir, ".system", "---\nname: hidden\n---\n")

        scan = skillhub.scan_all(str(self.vault_dir))
        by_slug = {it["slug"]: it for it in scan["items"]}
        self.assertNotIn(".system", by_slug)
        self.assertFalse(by_slug["same-skill"]["conflict"])
        self.assertTrue(by_slug["diff-skill"]["conflict"])

        req = {
            "vault": str(self.vault_dir),
            "items": [
                {
                    "slug": "same-skill",
                    "managed": True,
                    "chosen": "claude",
                    "targets": {"claude": True, "codex": True, "agy": True},
                },
                {
                    "slug": "diff-skill",
                    "managed": True,
                    "chosen": "codex",
                    "targets": {"claude": True, "codex": True, "agy": False},
                },
            ],
        }
        dry = skillhub.plan_or_apply({**req, "dryRun": True})
        self.assertFalse(self.vault_dir.exists(), "Dry-run must not touch disk")

        real = skillhub.plan_or_apply({**req, "dryRun": False})
        self.assertTrue(real["ok"])
        self.assertEqual(dry["stats"], real["stats"], "Dry-run stats must match actual execution 1:1")
        self.assertEqual(len(dry["commands"]), len(real["commands"]))

        # Verify winning content & symlinks
        self.assertIn("v2", (self.claude_dir / "diff-skill" / "SKILL.md").read_text(encoding="utf-8"))
        self.assertTrue((self.claude_dir / "diff-skill").is_symlink())
        self.assertTrue((self.codex_dir / "diff-skill").is_symlink())
        self.assertFalse((self.agy_dir / "diff-skill").exists())
        self.assertTrue((self.agy_dir / "same-skill").is_symlink())

        # Re-running apply immediately should be idempotent (0 commands)
        noop = skillhub.plan_or_apply({**req, "dryRun": True})
        self.assertEqual(noop["commands"], [])

    def test_vault_equals_harness_directory(self):
        self._make_skill(self.claude_dir, "host-skill", "---\nname: host-skill\ndescription: hi\n---\n")
        res = skillhub.plan_or_apply({
            "vault": str(self.agy_dir),
            "dryRun": False,
            "items": [{
                "slug": "host-skill",
                "managed": True,
                "chosen": "claude",
                "targets": {"claude": True, "codex": True, "agy": True},
            }],
        })
        self.assertTrue(res["ok"])
        self.assertTrue((self.agy_dir / "host-skill").is_dir())
        self.assertFalse((self.agy_dir / "host-skill").is_symlink(), "Vault host must remain physical dir")
        self.assertTrue((self.claude_dir / "host-skill").is_symlink())
        self.assertTrue((self.codex_dir / "host-skill").is_symlink())

        sc = skillhub.scan_all(str(self.agy_dir))
        agy_h = next(h for h in sc["harnesses"] if h["id"] == "agy")
        self.assertTrue(agy_h["isVaultHost"])

    def test_broken_symlink_and_restore_to_unmanaged(self):
        self._make_skill(self.claude_dir, "restore-me", "---\nname: restore-me\ndescription: r\n---\n")
        self.codex_dir.mkdir(parents=True, exist_ok=True)
        os.symlink(str(self.tmp / "non_existent_target"), str(self.codex_dir / "restore-me"))

        ap = skillhub.plan_or_apply({
            "vault": str(self.vault_dir),
            "dryRun": False,
            "items": [{
                "slug": "restore-me",
                "managed": True,
                "chosen": "claude",
                "targets": {"claude": True, "codex": True, "agy": False},
            }],
        })
        self.assertTrue(ap["ok"])
        self.assertTrue((self.codex_dir / "restore-me" / "SKILL.md").exists())

        # Now drag back out to unmanaged -> restores physical copies & removes from vault
        rev = skillhub.plan_or_apply({
            "vault": str(self.vault_dir),
            "dryRun": False,
            "items": [{
                "slug": "restore-me",
                "managed": False,
                "chosen": "vault",
                "targets": {},
            }],
        })
        self.assertTrue(rev["ok"])
        self.assertFalse((self.vault_dir / "restore-me").exists())
        self.assertFalse((self.claude_dir / "restore-me").is_symlink())
        self.assertTrue((self.claude_dir / "restore-me" / "SKILL.md").exists())
        self.assertFalse((self.codex_dir / "restore-me").is_symlink())
        self.assertTrue((self.codex_dir / "restore-me" / "SKILL.md").exists())

    def test_http_routes_and_api(self):
        code, hdr, _ = call_http("GET", "/")
        self.assertEqual(code, 302)
        self.assertIn("/scan.html", hdr)

        for route in ("/scan.html", "/config.html", "/organize.html", "/apply.html", "/assets/style.css", "/assets/app.js"):
            c, _, b = call_http("GET", route)
            self.assertEqual(c, 200, f"Route {route} failed")
            self.assertGreater(len(b), 100)

        c404, _, _ = call_http("GET", "/nonexistent")
        self.assertEqual(c404, 404)

        c_scan, _, b_scan = call_http("GET", f"/api/scan?vault={self.vault_dir}")
        self.assertEqual(c_scan, 200)
        parsed = json.loads(b_scan.decode("utf-8"))
        self.assertIn("harnesses", parsed)

        c_bad, _, _ = call_http("POST", "/api/apply", payload=b"{bad json")
        self.assertEqual(c_bad, 400)

    def test_javascript_syntax_in_all_pages(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node binary not found")

        js_targets = [(REPO_ROOT / "assets" / "app.js").read_text(encoding="utf-8")]
        for page in ("scan.html", "config.html", "organize.html", "apply.html"):
            html = (REPO_ROOT / page).read_text(encoding="utf-8")
            blocks = re.findall(r"<script>(.*?)</script>", html, flags=re.DOTALL)
            self.assertGreaterEqual(len(blocks), 1, f"{page} missing inline script")
            js_targets.extend(blocks)

        for idx, code in enumerate(js_targets):
            js_file = self.tmp / f"check_{idx}.js"
            js_file.write_text(code, encoding="utf-8")
            proc = subprocess.run([node, "--check", str(js_file)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, f"JS syntax error in target {idx}: {proc.stderr}")


if __name__ == "__main__":
    unittest.main()
