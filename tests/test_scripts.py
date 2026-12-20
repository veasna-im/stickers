"""Tests for verify.py and build_packs.py. Run: python3 -m unittest discover -s tests

They copy the repository into a temporary folder and break it on purpose. None of them use the
network: the build tests stub the download and the encoder."""
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
import build_packs  # noqa: E402
import stickerlib as sl  # noqa: E402
import verify  # noqa: E402


def copy_repo() -> pathlib.Path:
    d = pathlib.Path(tempfile.mkdtemp())
    for name in ("index.json", "packs", "provenance"):
        src = REPO / name
        (shutil.copytree if src.is_dir() else shutil.copy2)(src, d / name)
    return d


def problems(root, baseline=None):
    errors = []
    cand = verify.check_tree(root, errors)
    if baseline is not None:
        verify.check_baseline(sl.load_index(baseline), cand, errors)
    return errors


def tree_digest(root: pathlib.Path) -> dict:
    return {p.relative_to(root).as_posix(): sl.sha256(p.read_bytes())
            for p in sorted(root.rglob("*")) if p.is_file()}


class VerifyTests(unittest.TestCase):
    def setUp(self):
        self.base = copy_repo()
        self.cand = copy_repo()

    def tearDown(self):
        shutil.rmtree(self.base)
        shutil.rmtree(self.cand)

    def edit_index(self, fn):
        idx = sl.load_index(self.cand)
        fn(idx)
        (self.cand / "index.json").write_text(sl.dump_index(idx), encoding="utf-8")

    def test_repository_as_committed_is_clean(self):
        self.assertEqual(problems(REPO, REPO), [])

    def test_replacing_a_file_and_its_index_entry_together_fails(self):
        # The case a tree-only check misses: another valid WebP, with the index updated to match.
        a = self.cand / "packs/fluent3d/fire.webp"
        b = self.cand / "packs/fluent3d/rocket.webp"
        a.write_bytes(b.read_bytes())

        def fix(idx):
            for s in next(p for p in idx["packs"] if p["id"] == "fluent3d")["stickers"]:
                if s["id"] == "fire":
                    s["sha256"] = sl.sha256(a.read_bytes())
                    s["size"] = a.stat().st_size
        self.edit_index(fix)
        self.assertEqual(problems(self.cand), [], "the tree alone looks fine")
        errs = problems(self.cand, self.base)
        self.assertTrue(any("fluent3d/fire: sha256 changed" in e for e in errs), errs)

    def test_deleting_an_entry_and_its_file_fails(self):
        (self.cand / "packs/fluent3d/fire.webp").unlink()
        self.edit_index(lambda idx: next(p for p in idx["packs"] if p["id"] == "fluent3d")["stickers"].remove(
            next(s for s in next(p for p in idx["packs"] if p["id"] == "fluent3d")["stickers"] if s["id"] == "fire")))
        errs = problems(self.cand, self.base)
        self.assertTrue(any("fluent3d/fire: removed" in e for e in errs), errs)

    def test_duplicate_id_in_one_pack_fails_but_same_id_in_two_packs_passes(self):
        self.assertEqual(problems(self.cand), [])  # fire is in fluent3d and noto3d
        self.edit_index(lambda idx: idx["packs"][0]["stickers"].append(dict(idx["packs"][0]["stickers"][0])))
        self.assertTrue(any("listed twice" in e for e in problems(self.cand)))

    def test_unlisted_file_fails(self):
        shutil.copy2(self.cand / "packs/fluent3d/fire.webp", self.cand / "packs/fluent3d/extra.webp")
        self.assertTrue(any("not listed in index.json" in e for e in problems(self.cand)))

    def test_path_traversal_fails(self):
        self.edit_index(lambda idx: idx["packs"][0]["stickers"][0].update(file="../index.json"))
        self.assertTrue(any("file must be" in e for e in problems(self.cand)))

    def test_symlink_fails(self):
        f = self.cand / "packs/fluent3d/fire.webp"
        f.unlink()
        f.symlink_to(self.cand / "packs/fluent3d/rocket.webp")
        self.assertTrue(any("not a plain file" in e or "symlinks" in e for e in problems(self.cand)))

    def test_a_valid_append_passes(self):
        src = self.cand / "packs/fluent3d/fire.webp"
        shutil.copy2(src, self.cand / "packs/fluent3d/fire_two.webp")

        def add(idx):
            pack = next(p for p in idx["packs"] if p["id"] == "fluent3d")
            pack["version"] = 2
            entry = dict(next(s for s in pack["stickers"] if s["id"] == "fire"), id="fire_two",
                         file="packs/fluent3d/fire_two.webp", added_in=2)
            pack["stickers"].append(entry)
        self.edit_index(add)
        prov = json.loads((self.cand / "provenance/fluent3d.json").read_text())
        prov["fire_two"] = prov["fire"]
        (self.cand / "provenance/fluent3d.json").write_text(json.dumps(prov))
        self.assertEqual(problems(self.cand, self.base), [])

    def test_animated_or_oversized_files_fail(self):
        data = (self.cand / "packs/fluent3d/fire.webp").read_bytes()
        with self.assertRaises(ValueError):
            sl.check_sticker_bytes(data + b"\0" * (sl.STATIC_MAX))
        with self.assertRaises(ValueError):
            sl.webp_info(b"RIFF\x04\x00\x00\x00WEBP")


class BuildTests(unittest.TestCase):
    """build_packs.py on a copy of the repository, with downloads and cwebp stubbed."""

    def setUp(self):
        self.root = copy_repo()
        self.patches = [mock.patch.object(sl, "ROOT", self.root), mock.patch.object(verify.sl, "ROOT", self.root)]
        for p in self.patches:
            p.start()
        self.sample = (self.root / "packs/fluent3d/fire.webp").read_bytes()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.root)

    def run_build(self, argv, extra=(), fail_after=None):
        calls = {"n": 0}

        def fake_encode(png, out):
            calls["n"] += 1
            if fail_after is not None and calls["n"] > fail_after:
                raise RuntimeError("encoder broke")
            out.write_bytes(self.sample)
            return self.sample, 88
        stickers = build_packs.STICKERS + list(extra)
        with mock.patch.object(build_packs, "STICKERS", stickers), \
             mock.patch.object(build_packs, "fetch", return_value=b"png"), \
             mock.patch.object(build_packs, "encode", side_effect=fake_encode), \
             mock.patch.object(build_packs, "cwebp_version", return_value="cwebp test"), \
             mock.patch.object(build_packs.shutil, "which", return_value="/bin/cwebp"), \
             mock.patch.object(sys, "argv", ["build_packs.py", *argv]):
            return build_packs.main()

    def test_rerun_changes_nothing_and_needs_no_network(self):
        before = tree_digest(self.root)
        with mock.patch.object(build_packs, "fetch", side_effect=AssertionError("network used")):
            with mock.patch.object(sys, "argv", ["build_packs.py"]):
                self.assertEqual(build_packs.main(), 0)
        self.assertEqual(tree_digest(self.root), before)

    def test_one_pack_keeps_the_other(self):
        extra = [("new_one", "🆕", ["new"], ["ថ្មី"], "Fire", "1f195")]
        self.assertEqual(self.run_build(["--pack", "fluent3d"], extra), 0)
        idx = sl.load_index(self.root)
        self.assertEqual({p["id"] for p in idx["packs"]}, {"fluent3d", "noto3d"})
        self.assertEqual(len(next(p for p in idx["packs"] if p["id"] == "noto3d")["stickers"]), 64)
        self.assertEqual(problems(self.root, REPO), [])
        # And the other direction.
        self.assertEqual(self.run_build(["--pack", "noto3d"], extra), 0)
        self.assertEqual(len(next(p for p in sl.load_index(self.root)["packs"] if p["id"] == "fluent3d")["stickers"]), 65)

    def test_failure_after_one_encode_leaves_tree_untouched(self):
        before = tree_digest(self.root)
        extra = [("new_one", "🆕", ["new"], [], "Fire", "1f195"), ("new_two", "🆒", ["cool"], [], "Fire", "1f192")]
        self.assertEqual(self.run_build(["--pack", "fluent3d"], extra, fail_after=1), 1)
        self.assertEqual(tree_digest(self.root), before)

    def test_missing_encoder_fails_cleanly(self):
        before = tree_digest(self.root)
        extra = [("new_one", "🆕", ["new"], [], "Fire", "1f195")]
        with mock.patch.object(build_packs, "STICKERS", build_packs.STICKERS + extra), \
             mock.patch.object(build_packs.shutil, "which", return_value=None), \
             mock.patch.object(sys, "argv", ["build_packs.py"]):
            self.assertEqual(build_packs.main(), 1)
        self.assertEqual(tree_digest(self.root), before)


if __name__ == "__main__":
    unittest.main()
