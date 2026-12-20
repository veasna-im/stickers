#!/usr/bin/env python3
"""Check the sticker packs. Exit status 0 = good, 1 = problems (listed).

    python3 scripts/verify.py                      # this tree only
    python3 scripts/verify.py --baseline OLD_TREE  # also: nothing published in OLD_TREE changed

The baseline check is the one that protects apps already in use: every sticker in the baseline
must still be in this tree with the same path, size, SHA-256 and dimensions, and its file must
still hash to that SHA-256. Only additions pass. Changing a file *and* its index entry together
fails here, because the baseline still remembers the old hash. CI passes the protected target
branch as OLD_TREE, never a tree from the pull request itself.
"""
import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import stickerlib as sl  # noqa: E402

IMMUTABLE = ("file", "sha256", "size", "w", "h")


def check_tree(root: pathlib.Path, errors: list) -> dict:
    index = sl.load_index(root)
    if index.get("format") != sl.FORMAT:
        errors.append(f"index.json: format {index.get('format')}, expected {sl.FORMAT}")
        return index
    pack_ids, indexed_files = set(), set()
    for pack in index.get("packs", []):
        pid = pack.get("id", "")
        if not sl.SAFE_ID.match(pid):
            errors.append(f"pack id {pid!r}: not a safe name")
            continue
        if pid in pack_ids:
            errors.append(f"pack {pid}: listed twice")
        pack_ids.add(pid)
        version = pack.get("version")
        if not isinstance(version, int) or version < 1:
            errors.append(f"pack {pid}: version must be a whole number ≥ 1")
            version = 0
        title = pack.get("title", {})
        if not isinstance(title, dict) or not title.get("en"):
            errors.append(f"pack {pid}: title needs an English entry")
        if pack.get("release"):
            for key in ("licence", "licence_url", "credit"):
                if not pack.get(key):
                    errors.append(f"pack {pid}: a release pack needs {key}")
            src = pack.get("source", {})
            if not (isinstance(src, dict) and src.get("repo") and len(src.get("commit", "")) == 40):
                errors.append(f"pack {pid}: a release pack needs source.repo and a full source.commit")
        provenance = {}
        prov_path = root / "provenance" / f"{pid}.json"
        if prov_path.exists():
            provenance = json.loads(prov_path.read_text(encoding="utf-8"))
        elif pack.get("release"):
            errors.append(f"pack {pid}: provenance/{pid}.json is missing")
        ids = set()
        stickers = pack.get("stickers", [])
        if pack.get("release") and pack.get("icon") not in {s.get("id") for s in stickers}:
            errors.append(f"pack {pid}: icon must name one of its stickers")
        for s in stickers:
            sid = s.get("id", "")
            key = f"{pid}/{sid}"
            if not sl.SAFE_ID.match(sid):
                errors.append(f"{key}: not a safe sticker id")
                continue
            if sid in ids:
                errors.append(f"{key}: listed twice in its pack")
            ids.add(sid)
            want_file = f"packs/{pid}/{sid}.webp"
            if s.get("file") != want_file:
                errors.append(f"{key}: file must be {want_file}")
                continue
            path = root / want_file
            indexed_files.add(want_file)
            if path.is_symlink() or not path.is_file():
                errors.append(f"{key}: {want_file} is missing or not a plain file")
                continue
            data = path.read_bytes()
            if sl.sha256(data) != s.get("sha256") or len(data) != s.get("size"):
                errors.append(f"{key}: file bytes do not match the index (sha256/size)")
            try:
                info = sl.check_sticker_bytes(data)
                if (info["w"], info["h"]) != (s.get("w"), s.get("h")):
                    errors.append(f"{key}: index says {s.get('w')}x{s.get('h')}, file is {info['w']}x{info['h']}")
            except ValueError as e:
                errors.append(f"{key}: {e}")
            emoji = s.get("emoji")
            if not (isinstance(emoji, list) and 1 <= len(emoji) <= 3 and all(isinstance(x, str) and x for x in emoji)):
                errors.append(f"{key}: emoji must be a list of 1 to 3 non-empty strings")
            kw = s.get("keywords")
            if not (isinstance(kw, dict) and all(isinstance(v, list) and all(isinstance(x, str) and x for x in v) for v in kw.values())
                    and "en" in kw):
                errors.append(f"{key}: keywords must be {{\"en\": [...], \"km\": [...]}}")
            added = s.get("added_in")
            if not isinstance(added, int) or not (1 <= added <= max(version, 1)):
                errors.append(f"{key}: added_in must be between 1 and the pack version")
            if pack.get("release") and sid not in provenance:
                errors.append(f"{key}: no provenance entry")
    # Nothing in packs/ that the index doesn't list (a stray file would ship unchecked).
    packs_dir = root / "packs"
    if packs_dir.exists():
        for f in sorted(packs_dir.rglob("*")):
            rel = f.relative_to(root).as_posix()
            if f.is_symlink():
                errors.append(f"{rel}: symlinks are not allowed")
            elif f.is_file() and rel not in indexed_files:
                errors.append(f"{rel}: not listed in index.json")
    return index


def check_baseline(base: dict, cand: dict, errors: list) -> None:
    cand_packs = {p.get("id"): p for p in cand.get("packs", [])}
    for bpack in base.get("packs", []):
        pid = bpack.get("id")
        cpack = cand_packs.get(pid)
        if cpack is None:
            errors.append(f"pack {pid}: removed (published packs stay)")
            continue
        if isinstance(bpack.get("version"), int) and cpack.get("version", 0) < bpack["version"]:
            errors.append(f"pack {pid}: version went down")
        cst = {s.get("id"): s for s in cpack.get("stickers", [])}
        for bs in bpack.get("stickers", []):
            key = f"{pid}/{bs.get('id')}"
            cs = cst.get(bs.get("id"))
            if cs is None:
                errors.append(f"{key}: removed (published stickers stay)")
                continue
            for field in IMMUTABLE:
                if field in bs and bs[field] != cs.get(field):
                    errors.append(f"{key}: {field} changed from {bs[field]!r} to {cs.get(field)!r}")
            if "added_in" in bs and bs["added_in"] != cs.get("added_in"):
                errors.append(f"{key}: added_in changed")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(sl.ROOT))
    ap.add_argument("--baseline", help="a checkout of the protected branch to compare against")
    args = ap.parse_args()
    errors: list = []
    cand = check_tree(pathlib.Path(args.root), errors)
    if args.baseline:
        bdir = pathlib.Path(args.baseline)
        if not (bdir / "index.json").exists():
            errors.append(f"baseline {bdir}: no index.json (an expected baseline must exist)")
        else:
            check_baseline(sl.load_index(bdir), cand, errors)
    if errors:
        print(f"{len(errors)} problem(s):")
        for e in errors:
            print(" -", e)
        return 1
    n = sum(len(p.get("stickers", [])) for p in cand.get("packs", []))
    print(f"ok: {len(cand.get('packs', []))} packs, {n} stickers" + (" (baseline unchanged)" if args.baseline else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
