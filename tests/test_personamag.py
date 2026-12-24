"""Unit and CLI tests for PersonaMag (stdlib unittest only)."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_DIR = REPO_ROOT / "templates" / "persona-template"
SCHEMA_PATH = REPO_ROOT / "schema" / "persona.schema.json"

sys.path.insert(0, str(REPO_ROOT))

from personamag import (  # noqa: E402
    Magazine,
    PersonaValidationError,
    load_pack,
    pack_round,
    unpack_round,
    validate_manifest,
    validate_pack,
)


def _write_round(
    root: Path,
    manifest: dict[str, Any],
    prompt: str = "<!-- placeholder prompt -->\n",
    extra_files: dict[str, bytes | str] | None = None,
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "persona.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    prompt_rel = manifest.get("prompt", "prompt.md")
    if isinstance(prompt_rel, str) and not prompt_rel.startswith("/") and ".." not in prompt_rel:
        p = root / prompt_rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(prompt, encoding="utf-8")
    if extra_files:
        for rel, content in extra_files.items():
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                target.write_bytes(content)
            else:
                target.write_text(content, encoding="utf-8")
    return root


def _base_manifest(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "schema_version": "1.0",
        "id": "sample-round",
        "name": "Sample Round",
        "version": "1.0.0",
        "author": "Test Author",
        "description": "Structural test round only.",
        "tags": ["test"],
    }
    data.update(overrides)
    return data


def _run_cli(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "personamag", *args],
        cwd=str(cwd or REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )


class TestSchemaAndTemplate(unittest.TestCase):
    def test_schema_file_valid_json(self) -> None:
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        self.assertEqual(schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
        self.assertEqual(
            set(schema["required"]), {"name", "version", "author", "description", "tags"}
        )
        self.assertFalse(schema["additionalProperties"])

    def test_blank_template_validates_and_loads(self) -> None:
        res = validate_pack(TEMPLATE_DIR)
        self.assertTrue(res.valid, f"Template failed validation: {res.errors}")
        self.assertEqual(res.resolved_id, "template-round")
        self.assertEqual(res.skill_paths, [])
        self.assertIsNone(res.avatar_path)

        bundle = load_pack(TEMPLATE_DIR)
        self.assertEqual(bundle.id, "template-round")
        self.assertEqual(bundle.version, "0.1.0")
        self.assertTrue(bundle.checksum.startswith("sha256:"))
        self.assertEqual(bundle.skills, [])
        self.assertIsNone(bundle.avatar)


class TestValidationRejections(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_missing_manifest(self) -> None:
        empty = self.tmp / "empty"
        empty.mkdir()
        res = validate_pack(empty)
        self.assertFalse(res.valid)
        self.assertTrue(any("persona.json" in e for e in res.errors))

    def test_invalid_json(self) -> None:
        bad = self.tmp / "bad-json"
        bad.mkdir()
        (bad / "persona.json").write_text("{not valid json", encoding="utf-8")
        res = validate_pack(bad)
        self.assertFalse(res.valid)
        self.assertTrue(any("invalid JSON" in e for e in res.errors))

    def test_non_object_root(self) -> None:
        errors, _ = validate_manifest(["not", "an", "object"])
        self.assertTrue(any("JSON object" in e for e in errors))

    def test_missing_required_fields(self) -> None:
        errors, _ = validate_manifest({})
        for req in ("name", "version", "author", "description", "tags"):
            self.assertTrue(any(req in e for e in errors), f"Missing error for {req}")

    def test_invalid_semver_and_whitespace_strings(self) -> None:
        errors, _ = validate_manifest(
            _base_manifest(name="   ", author="", version="v1.0", tags=["ok", "ok", "bad tag!"])
        )
        self.assertTrue(any("name:" in e for e in errors))
        self.assertTrue(any("author:" in e for e in errors))
        self.assertTrue(any("version:" in e for e in errors))
        self.assertTrue(any("duplicate tag" in e for e in errors))
        self.assertTrue(any("invalid tag" in e for e in errors))

    def test_unknown_keys_and_bad_schema_version(self) -> None:
        errors, _ = validate_manifest(
            _base_manifest(
                schema_version="2.0",
                promt="prompt.md",
                voice={"spedd": 1.0},
                style={"temp": 0.5},
            )
        )
        self.assertTrue(any("schema_version" in e for e in errors))
        self.assertTrue(any("promt" in e for e in errors))
        self.assertTrue(any("spedd" in e for e in errors))
        self.assertTrue(any("temp" in e for e in errors))

    def test_booleans_and_out_of_range_numbers_rejected(self) -> None:
        errors, _ = validate_manifest(
            _base_manifest(
                voice={"speed": True, "pitch": 0},
                style={"temperature": 2.5, "top_p": -0.1, "max_tokens": False},
            )
        )
        self.assertTrue(any("voice.speed" in e for e in errors))
        self.assertTrue(any("voice.pitch" in e for e in errors))
        self.assertTrue(any("style.temperature" in e for e in errors))
        self.assertTrue(any("style.top_p" in e for e in errors))
        self.assertTrue(any("style.max_tokens" in e for e in errors))

    def test_path_traversal_and_missing_assets(self) -> None:
        r = _write_round(
            self.tmp / "traversal",
            _base_manifest(
                prompt="../secret.md",
                skills=["skills/missing.md", "/abs/evil.md"],
                avatar="avatar.exe",
            ),
        )
        res = validate_pack(r)
        self.assertFalse(res.valid)
        self.assertTrue(any("prompt: unsafe path" in e for e in res.errors))
        self.assertTrue(any("not found" in e for e in res.errors))
        self.assertTrue(any("/abs/evil.md" in e for e in res.errors))
        self.assertTrue(any("unsupported image extension" in e for e in res.errors))

    def test_empty_prompt_and_zero_byte_avatar_rejected(self) -> None:
        r = _write_round(
            self.tmp / "empty-assets",
            _base_manifest(avatar="avatar.png"),
            prompt="   \n\t ",
            extra_files={"avatar.png": b""},
        )
        res = validate_pack(r)
        self.assertFalse(res.valid)
        self.assertTrue(any("empty or whitespace-only" in e for e in res.errors))
        self.assertTrue(any("0 bytes" in e for e in res.errors))

    def test_non_utf8_prompt_rejected(self) -> None:
        r = self.tmp / "bad-utf8"
        r.mkdir()
        (r / "persona.json").write_text(json.dumps(_base_manifest()), encoding="utf-8")
        (r / "prompt.md").write_bytes(b"\xff\xfe\x00\x01")
        res = validate_pack(r)
        self.assertFalse(res.valid)
        self.assertTrue(any("UTF-8" in e for e in res.errors))

    def test_symlink_escape_rejected(self) -> None:
        outside = self.tmp / "outside.md"
        outside.write_text("secret", encoding="utf-8")
        r = _write_round(self.tmp / "symlink-pack", _base_manifest())
        link = r / "skills" / "escape.md"
        link.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(outside, link)
        res = validate_pack(r)
        self.assertFalse(res.valid)
        self.assertTrue(any("escapes the pack directory" in e for e in res.errors))

    def test_zip_slip_and_symlink_and_corrupt_zip_rejected(self) -> None:
        slip = self.tmp / "slip.zip"
        with zipfile.ZipFile(slip, "w") as zf:
            zf.writestr("../evil.txt", "nope")
        res = validate_pack(slip)
        self.assertFalse(res.valid)
        self.assertTrue(any("Unsafe archive entry" in e for e in res.errors))

        sym = self.tmp / "sym.zip"
        with zipfile.ZipFile(sym, "w") as zf:
            zi = zipfile.ZipInfo("link.md")
            zi.external_attr = 0o120777 << 16
            zf.writestr(zi, "/etc/passwd")
        res_sym = validate_pack(sym)
        self.assertFalse(res_sym.valid)
        self.assertTrue(any("symlink" in e for e in res_sym.errors))

        corrupt = self.tmp / "corrupt.zip"
        corrupt.write_bytes(b"not a zip")
        res_corrupt = validate_pack(corrupt)
        self.assertFalse(res_corrupt.valid)
        self.assertTrue(any("Corrupt" in e for e in res_corrupt.errors))

    def test_zip_multiple_manifests_rejected(self) -> None:
        dup = self.tmp / "dup.zip"
        manifest = json.dumps(_base_manifest())
        with zipfile.ZipFile(dup, "w") as zf:
            zf.writestr("persona.json", manifest)
            zf.writestr("prompt.md", "placeholder")
            zf.writestr("sub/persona.json", manifest)
        res = validate_pack(dup)
        self.assertFalse(res.valid)
        self.assertTrue(any("multiple persona.json" in e for e in res.errors))


class TestSkillsAvatarPackUnpack(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_skills_autodiscovery_and_avatar_bytes(self) -> None:
        png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
        r = _write_round(
            self.tmp / "rich",
            _base_manifest(avatar="avatar.PNG"),
            extra_files={
                "skills/.gitkeep": "",
                "skills/beta.md": "<!-- skill beta -->\n",
                "skills/alpha.txt": "skill alpha",
                "avatar.PNG": png_bytes,
            },
        )
        bundle = load_pack(r)
        self.assertEqual([s.name for s in bundle.skills], ["alpha", "beta"])
        self.assertIsNotNone(bundle.avatar)
        self.assertEqual(bundle.avatar.mime_type, "image/png")
        self.assertEqual(bundle.read_avatar_bytes(), png_bytes)

        d = bundle.to_dict(include_avatar_bytes=True)
        self.assertEqual(base64.b64decode(d["avatar"]["data_base64"]), png_bytes)

        rendered = bundle.render_system_prompt(include_skills=True)
        self.assertIn("Loaded Skills", rendered)
        self.assertIn("skill alpha", rendered)

    def test_explicit_empty_skills_skips_autodiscovery(self) -> None:
        r = _write_round(
            self.tmp / "explicit-empty",
            _base_manifest(skills=[]),
            extra_files={"skills/ignored.md": "ignored"},
        )
        bundle = load_pack(r)
        self.assertEqual(bundle.skills, [])

    def test_deterministic_pack_and_safe_unpack(self) -> None:
        zip_a = pack_round(TEMPLATE_DIR, self.tmp / "a.zip")
        zip_b = pack_round(TEMPLATE_DIR, self.tmp / "b.zip")
        self.assertEqual(
            hashlib.sha256(zip_a.read_bytes()).digest(),
            hashlib.sha256(zip_b.read_bytes()).digest(),
        )
        dest = unpack_round(zip_a, self.tmp / "extracted")
        self.assertTrue((dest / "persona.json").is_file())
        self.assertTrue((dest / "prompt.md").is_file())
        self.assertTrue(validate_pack(dest).valid)

        with self.assertRaises(FileExistsError):
            unpack_round(zip_a, dest, force=False)
        unpack_round(zip_a, dest, force=True)

    def test_single_top_level_folder_zip_accepted(self) -> None:
        nested_zip = self.tmp / "nested.zip"
        with zipfile.ZipFile(nested_zip, "w") as zf:
            zf.writestr("my-pack/persona.json", json.dumps(_base_manifest(id="nested-pack")))
            zf.writestr("my-pack/prompt.md", "<!-- nested placeholder -->\n")
        bundle = load_pack(nested_zip)
        self.assertEqual(bundle.id, "nested-pack")
        self.assertEqual(bundle.source_type, "zip")


class TestMagazineHotSwap(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.mag_dir = self.tmp / "magazine"
        _write_round(self.mag_dir / "alpha", _base_manifest(id="alpha", name="Alpha", version="1.0.0"))
        _write_round(self.mag_dir / "beta", _base_manifest(id="beta", name="Beta", version="2.0.0"))
        pack_round(TEMPLATE_DIR, self.mag_dir / "template-round-0.1.0.zip")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_load_switch_callback_and_safe_failure(self) -> None:
        events: list[tuple[str | None, str]] = []
        mag = Magazine(
            self.mag_dir,
            on_swap=lambda old, new: events.append((old["id"] if old else None, new.id)),
        )
        self.assertIsNone(mag.current())

        res1 = mag.load("alpha")
        self.assertIsNone(res1.unloaded)
        self.assertEqual(res1.active.id, "alpha")

        res2 = mag.switch("beta")
        self.assertEqual(res2.unloaded["id"], "alpha")
        self.assertEqual(res2.active.id, "beta")
        self.assertEqual(events, [(None, "alpha"), ("alpha", "beta")])

        # Create malformed round and ensure switching to it keeps 'beta' active.
        bad = self.mag_dir / "broken"
        bad.mkdir()
        (bad / "persona.json").write_text('{"name": "Only Name"}', encoding="utf-8")
        with self.assertRaises(PersonaValidationError):
            mag.switch("broken")
        self.assertEqual(mag.current().id, "beta")

        # Switch to zip round works seamlessly.
        res3 = mag.switch("template-round")
        self.assertEqual(res3.unloaded["id"], "beta")
        self.assertEqual(res3.active.id, "template-round")
        self.assertEqual(res3.active.source_type, "zip")

        listed = mag.list_packs()
        active_ids = [item["id"] for item in listed if item["active"]]
        self.assertEqual(active_ids, ["template-round"])
        invalid_sources = [item["source"] for item in listed if not item["valid"]]
        self.assertEqual(invalid_sources, ["broken"])

        mag.unload()
        self.assertIsNone(mag.current())

    def test_multi_bot_slots_and_cross_instance_sync(self) -> None:
        bot1 = Magazine(self.mag_dir, slot="bot-1")
        bot2 = Magazine(self.mag_dir, slot="bot-2")
        bot1.load("alpha")
        bot2.load("beta")
        self.assertEqual(bot1.current().id, "alpha")
        self.assertEqual(bot2.current().id, "beta")

        # External instance switches bot-1 -> original instance sees swap automatically.
        external = Magazine(self.mag_dir, slot="bot-1")
        external.switch("template-round")
        self.assertEqual(bot1.current().id, "template-round")
        self.assertEqual(bot2.current().id, "beta")


class TestCLIAndAdapters(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_cli_full_lifecycle_on_template(self) -> None:
        mag_dir = self.tmp / "mag"
        mag_dir.mkdir()
        copied = mag_dir / "template-round"
        shutil.copytree(TEMPLATE_DIR, copied)

        # validate
        p = _run_cli("validate", str(TEMPLATE_DIR))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("VALID: template-round", p.stdout)

        # pack
        zip_path = self.tmp / "template-round-0.1.0.zip"
        p = _run_cli("pack", str(copied), "-o", str(zip_path))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(zip_path.is_file())

        # unpack
        unpacked = self.tmp / "unpacked"
        p = _run_cli("unpack", str(zip_path), "-o", str(unpacked))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue((unpacked / "persona.json").is_file())

        # put zip inside magazine too under a different name for switching test
        zip_in_mag = mag_dir / "template-copy.zip"
        shutil.copy2(zip_path, zip_in_mag)

        # list
        p = _run_cli("list", "--mag", str(mag_dir))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("template-round", p.stdout)

        # load folder template
        p = _run_cli("load", str(copied), "--mag", str(mag_dir))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("Active:   template-round", p.stdout)

        # current --json
        p = _run_cli("current", "--mag", str(mag_dir), "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        payload = json.loads(p.stdout)
        self.assertEqual(payload["id"], "template-round")
        self.assertEqual(payload["version"], "0.1.0")
        self.assertIn("system_prompt", payload)

        # switch to zip path
        p = _run_cli("switch", str(zip_in_mag), "--mag", str(mag_dir), "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        swap = json.loads(p.stdout)
        self.assertEqual(swap["unloaded"]["id"], "template-round")
        self.assertEqual(swap["active"]["source_type"], "zip")

        # invalid pack returns exit code 1 with clear error message
        bad = self.tmp / "bad"
        bad.mkdir()
        (bad / "persona.json").write_text("{}", encoding="utf-8")
        p = _run_cli("validate", str(bad))
        self.assertEqual(p.returncode, 1)
        self.assertIn("missing required field", p.stderr)

    def test_adapter_examples_run(self) -> None:
        for script in ("generic_chatbot.py", "multi_bot_grok_style.py"):
            proc = subprocess.run(
                [sys.executable, str(REPO_ROOT / "examples" / script)],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, f"{script} failed:\n{proc.stderr}")


if __name__ == "__main__":
    unittest.main()
