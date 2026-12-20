#!/usr/bin/env python3
"""Add stickers to the shared packs. Published files are never rebuilt.

    python3 scripts/build_packs.py                 # add what is missing, in every pack
    python3 scripts/build_packs.py --pack fluent3d # one pack only

What it does, in order:
1. Checks the tree as it is (scripts/verify.py rules). A tree with problems is never built on.
2. Finds the stickers listed in STICKERS that a pack does not have yet. None missing: it stops
   here, without touching the network.
3. Downloads each new source from the pack's **pinned upstream commit**, encodes it with cwebp
   into a staging folder and checks the result against the contract.
4. Only when every new sticker succeeded: moves the files into packs/, records provenance, raises
   the pack's version, and replaces index.json last, in one step. On any failure the staging
   folder is removed, nothing in packs/ or index.json changes, and the exit status is 1.

A sticker already in a pack is skipped by id, so its bytes and hash never change. New art always
gets a new id. Changing a pack's pinned commit affects only stickers added after the change.
Requires cwebp on PATH (its version is recorded in provenance).
"""
import argparse
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import stickerlib as sl  # noqa: E402
import verify  # noqa: E402

QUALITIES = (88, 80, 72)
CWEBP_FLAGS = ["-quiet", "-resize", str(sl.SIDE), "0", "-metadata", "none"]

# Each pack's upstream, pinned to one commit. `release: False` packs stay in the repo but are
# not bundled or served by the apps (their licence is not confirmed).
PACKS = {
    "fluent3d": {
        "title": {"en": "Fluent 3D", "km": "Fluent 3D"},
        "release": True,
        "licence": "MIT",
        "licence_url": "https://github.com/microsoft/fluentui-emoji/blob/1ffb34c752ecf5d402f04cfb4b392c77f57c54bc/LICENSE",
        "credit": "Sticker pack: Fluent Emoji by Microsoft (MIT).",
        "source": {"repo": "microsoft/fluentui-emoji", "commit": "1ffb34c752ecf5d402f04cfb4b392c77f57c54bc"},
        "icon": "grinning_face",
    },
    "noto3d": {
        "title": {"en": "Noto 3D", "km": "Noto 3D"},
        "release": False,
        "licence": "unconfirmed: the repository is OFL-1.1 and the 3D renders carry no licence of their own",
        "licence_url": "https://github.com/googlefonts/noto-emoji/blob/3f09871afd5de7289104b2feb6192f5c196af32a/LICENSE",
        "credit": "",
        "source": {"repo": "googlefonts/noto-emoji", "commit": "3f09871afd5de7289104b2feb6192f5c196af32a"},
        "icon": "grinning_face",
    },
}

# (sticker_id, emoji, English keywords, Khmer keywords, Fluent asset dir, Noto codepoints)
STICKERS = [
    ("grinning_face", "😀", ["grin", "happy"], ["ញញឹម"], "Grinning face", "1f600"),
    ("grinning_face_with_big_eyes", "😃", ["happy", "joy"], ["សប្បាយ"], "Grinning face with big eyes", "1f603"),
    ("grinning_face_with_smiling_eyes", "😄", ["happy", "smile"], ["ញញឹម", "សប្បាយ"], "Grinning face with smiling eyes", "1f604"),
    ("beaming_face_with_smiling_eyes", "😁", ["beam", "grin"], ["សើច"], "Beaming face with smiling eyes", "1f601"),
    ("grinning_squinting_face", "😆", ["laugh", "lol"], ["សើច"], "Grinning squinting face", "1f606"),
    ("smiling_face_with_smiling_eyes", "😊", ["blush", "happy"], ["សប្បាយចិត្ត"], "Smiling face with smiling eyes", "1f60a"),
    ("face_savoring_food", "😋", ["yum", "tasty"], ["ឆ្ងាញ់"], "Face savoring food", "1f60b"),
    ("zany_face", "🤪", ["crazy", "goofy"], ["ឆ្កួត"], "Zany face", "1f92a"),
    ("winking_face", "😉", ["wink"], ["មិចភ្នែក"], "Winking face", "1f609"),
    ("star_struck", "🤩", ["star", "excited"], ["រំភើប"], "Star-struck", "1f929"),
    ("smiling_face_with_hearts", "🥰", ["love", "hearts"], ["ស្រលាញ់"], "Smiling face with hearts", "1f970"),
    ("smiling_face_with_heart_eyes", "😍", ["love", "adore"], ["ស្រលាញ់"], "Smiling face with heart-eyes", "1f60d"),
    ("face_blowing_a_kiss", "😘", ["kiss", "love"], ["ថើប"], "Face blowing a kiss", "1f618"),
    ("face_with_tongue", "😛", ["tongue", "playful"], ["លៀនអណ្ដាត"], "Face with tongue", "1f61b"),
    ("squinting_face_with_tongue", "😜", ["wink", "crazy"], ["លេងសើច"], "Squinting face with tongue", "1f61c"),
    ("rolling_on_the_floor_laughing", "🤣", ["rofl", "laugh"], ["សើច"], "Rolling on the floor laughing", "1f923"),
    ("face_with_tears_of_joy", "😂", ["lol", "cry-laugh"], ["សើច"], "Face with tears of joy", "1f602"),
    ("face_with_rolling_eyes", "🙄", ["eyeroll"], ["ធុញ"], "Face with rolling eyes", "1f644"),
    ("face_with_open_mouth", "😮", ["wow", "surprise"], ["ភ្ញាក់ផ្អើល"], "Face with open mouth", "1f62e"),
    ("astonished_face", "😲", ["shock", "wow"], ["ភ្ញាក់ផ្អើល"], "Astonished face", "1f632"),
    ("flushed_face", "😳", ["blush", "oops"], ["ខ្មាស់"], "Flushed face", "1f633"),
    ("pleading_face", "🥺", ["please", "puppy-eyes"], ["អង្វរ"], "Pleading face", "1f97a"),
    ("crying_face", "😢", ["cry", "sad"], ["យំ", "ក្រៀមក្រំ"], "Crying face", "1f622"),
    ("loudly_crying_face", "😭", ["sob", "cry"], ["យំ"], "Loudly crying face", "1f62d"),
    ("face_screaming_in_fear", "😱", ["scream", "shock"], ["ខ្លាច"], "Face screaming in fear", "1f631"),
    ("confounded_face", "😖", ["confused", "ugh"], ["ច្របូកច្របល់"], "Confounded face", "1f616"),
    ("pouting_face", "😡", ["angry", "mad"], ["ខឹង"], "Pouting face", "1f621"),
    ("sleeping_face", "😴", ["sleep", "zzz"], ["ដេក", "ងងុយ"], "Sleeping face", "1f634"),
    ("face_with_medical_mask", "😷", ["mask", "sick"], ["ឈឺ"], "Face with medical mask", "1f637"),
    ("thinking_face", "🤔", ["think", "hmm"], ["គិត"], "Thinking face", "1f914"),
    ("smirking_face", "😏", ["smirk", "sly"], ["ញញឹម"], "Smirking face", "1f60f"),
    ("unamused_face", "😒", ["meh", "unimpressed"], ["ធុញ"], "Unamused face", "1f612"),
    ("shushing_face", "🤫", ["shh", "quiet"], ["ស្ងាត់"], "Shushing face", "1f92b"),
    ("face_with_hand_over_mouth", "🤭", ["oops", "giggle"], ["សើច"], "Face with hand over mouth", "1f92d"),
    ("hot_face", "🥵", ["hot", "heat"], ["ក្ដៅ"], "Hot face", "1f975"),
    ("cold_face", "🥶", ["cold", "freeze"], ["ត្រជាក់"], "Cold face", "1f976"),
    ("exploding_head", "🤯", ["mind-blown", "shock"], ["ភ្ញាក់ផ្អើល"], "Exploding head", "1f92f"),
    ("partying_face", "🥳", ["party", "celebrate"], ["ជប់លៀង", "អបអរ"], "Partying face", "1f973"),
    ("thumbs_up", "👍", ["like", "ok"], ["ល្អ"], "Thumbs up", "1f44d"),
    ("thumbs_down", "👎", ["dislike", "no"], ["មិនល្អ"], "Thumbs down", "1f44e"),
    ("ok_hand", "👌", ["ok", "perfect"], ["អូខេ", "ល្អ"], "Ok hand", "1f44c"),
    ("crossed_fingers", "🤞", ["luck", "hope"], ["សំណាង"], "Crossed fingers", "1f91e"),
    ("clapping_hands", "👏", ["clap", "bravo"], ["ទះដៃ"], "Clapping hands", "1f44f"),
    ("raised_hands", "🙌", ["hooray", "celebrate"], ["អបអរ"], "Raising hands", "1f64c"),
    ("folded_hands", "🙏", ["thanks", "pray"], ["អរគុណ", "សូម"], "Folded hands", "1f64f"),
    ("flexed_biceps", "💪", ["strong", "muscle"], ["ខ្លាំង"], "Flexed biceps", "1f4aa"),
    ("waving_hand", "👋", ["hi", "bye"], ["សួស្ដី", "លាហើយ"], "Waving hand", "1f44b"),
    ("red_heart", "❤", ["love", "heart"], ["ស្រលាញ់", "បេះដូង"], "Red heart", "2764"),
    ("broken_heart", "💔", ["heartbreak", "sad"], ["ខូចចិត្ត"], "Broken heart", "1f494"),
    ("sparkling_heart", "💖", ["love", "sparkle"], ["ស្រលាញ់", "បេះដូង"], "Sparkling heart", "1f496"),
    ("fire", "🔥", ["fire", "lit"], ["ភ្លើង"], "Fire", "1f525"),
    ("sparkles", "✨", ["sparkle", "shiny"], ["ភ្លឺ"], "Sparkles", "2728"),
    ("hundred_points_symbol", "💯", ["hundred", "perfect"], ["ល្អឥតខ្ចោះ"], "Hundred points", "1f4af"),
    ("party_popper", "🎉", ["party", "celebrate"], ["អបអរ"], "Party popper", "1f389"),
    ("rocket", "🚀", ["rocket", "launch"], ["រ៉ុក្កែត"], "Rocket", "1f680"),
    ("trophy", "🏆", ["win", "trophy"], ["ពានរង្វាន់", "ឈ្នះ"], "Trophy", "1f3c6"),
    ("1st_place_medal", "🥇", ["gold", "first"], ["លេខមួយ"], "1st place medal", "1f947"),
    ("bouquet", "💐", ["flowers", "congrats"], ["ផ្កា"], "Bouquet", "1f490"),
    ("dog_face", "🐶", ["dog", "puppy"], ["ឆ្កែ"], "Dog face", "1f436"),
    ("cat_face", "🐱", ["cat", "kitty"], ["ឆ្មា"], "Cat face", "1f431"),
    ("panda", "🐼", ["panda"], ["ផេនដា"], "Panda", "1f43c"),
    ("pizza", "🍕", ["pizza", "food"], ["ភីហ្សា"], "Pizza", "1f355"),
    ("birthday_cake", "🎂", ["cake", "birthday"], ["ខួបកំណើត", "នំ"], "Birthday cake", "1f382"),
    ("hot_beverage", "☕", ["coffee", "tea"], ["កាហ្វេ", "តែ"], "Hot beverage", "2615"),
]


def fetch(url: str, attempts: int = 3) -> bytes:
    """GET with retries: raw.githubusercontent.com answers 404 to some first-time requests."""
    last = None
    for i in range(attempts):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "veasna-stickers-build/2"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            last = e
            if e.code != 404:
                raise
            time.sleep(1.0 + i)
    raise last


def source_paths(pack_id: str, entry) -> list:
    _sid, _emoji, _en, _km, fluent_dir, noto_cp = entry
    if pack_id == "fluent3d":
        snake = fluent_dir.lower().replace(" ", "_")
        # No-skin-tone assets: <dir>/3D/<snake>_3d.png; skin-tone ones live under Default/.
        return [f"assets/{fluent_dir}/3D/{snake}_3d.png",
                f"assets/{fluent_dir}/Default/3D/{snake}_3d_default.png"]
    if pack_id == "noto3d":
        return [f"3D/png/512/emoji_u{noto_cp}.png"] if noto_cp else []
    raise KeyError(pack_id)


def cwebp_version() -> str:
    out = subprocess.run(["cwebp", "-version"], check=True, capture_output=True, text=True)
    return "cwebp " + out.stdout.strip().splitlines()[0]


def encode(png: bytes, out: pathlib.Path) -> tuple:
    """PNG → static WebP within the contract. Returns (bytes, quality used)."""
    src = out.with_suffix(".src.png")
    src.write_bytes(png)
    try:
        for q in QUALITIES:
            subprocess.run(["cwebp", *CWEBP_FLAGS, "-q", str(q), str(src), "-o", str(out)],
                           check=True, capture_output=True)
            data = out.read_bytes()
            if len(data) <= sl.STATIC_MAX:
                return data, q
        raise RuntimeError(f"cannot get under {sl.STATIC_MAX} bytes")
    finally:
        src.unlink(missing_ok=True)


def missing_for(index: dict, pack_id: str) -> list:
    pack = next((p for p in index["packs"] if p["id"] == pack_id), None)
    have = {s["id"] for s in (pack or {}).get("stickers", [])}
    return [e for e in STICKERS if e[0] not in have and source_paths(pack_id, e)]


def build_pack(pack_id: str, index: dict, staging: pathlib.Path, encoder: str) -> tuple:
    """New stickers for one pack, encoded into `staging`. Returns (pack, new entries, provenance)."""
    meta = PACKS[pack_id]
    pack = next((p for p in index["packs"] if p["id"] == pack_id), None)
    if pack is None:
        pack = {"id": pack_id, "version": 0, "kind": "webp", "stickers": [], **meta}
    new_version = pack["version"] + 1
    commit = meta["source"]["commit"]
    base = f"https://raw.githubusercontent.com/{meta['source']['repo']}/{commit}/"
    (staging / pack_id).mkdir(parents=True, exist_ok=True)
    entries, prov = [], {}
    for e in missing_for(index, pack_id):
        sid, emoji, en, km = e[0], e[1], e[2], e[3]
        if (sl.ROOT / "packs" / pack_id / f"{sid}.webp").exists():
            raise RuntimeError(f"{pack_id}/{sid}: a file exists that the index does not list")
        png, used = None, None
        for path in source_paths(pack_id, e):
            try:
                png = fetch(base + urllib.parse.quote(path))
                used = path
                break
            except urllib.error.HTTPError:
                continue
        if png is None:
            raise RuntimeError(f"{pack_id}/{sid}: no source file at {commit[:12]}")
        data, q = encode(png, staging / pack_id / f"{sid}.webp")
        info = sl.check_sticker_bytes(data)
        entries.append({"id": sid, "emoji": [emoji], "keywords": {"en": en, "km": km},
                        "file": f"packs/{pack_id}/{sid}.webp", "size": len(data), "sha256": sl.sha256(data),
                        "w": info["w"], "h": info["h"], "added_in": new_version})
        prov[sid] = {"source_repo": meta["source"]["repo"], "source_commit": commit, "source_path": used,
                     "source_sha256": sl.sha256(png), "encoder": encoder, "quality": q,
                     "flags": " ".join(CWEBP_FLAGS)}
    return pack, entries, prov


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pack", choices=sorted(PACKS), action="append")
    args = ap.parse_args()
    errors: list = []
    index = verify.check_tree(sl.ROOT, errors)
    if errors:
        print("The tree has problems; fix them before adding stickers:")
        for e in errors:
            print(" -", e)
        return 1
    wanted = [p for p in (args.pack or sorted(PACKS)) if missing_for(index, p)]
    if not wanted:
        print("Nothing to add.")
        return 0
    if not shutil.which("cwebp"):
        print("cwebp is not on PATH")
        return 1
    encoder = cwebp_version()
    staging = pathlib.Path(tempfile.mkdtemp(prefix=".staging-", dir=sl.ROOT))
    try:
        results = [build_pack(pid, index, staging, encoder) for pid in wanted]
        # Everything built: publish files first, provenance next, the index last.
        for pack, entries, prov in results:
            pid = pack["id"]
            dest = sl.ROOT / "packs" / pid
            dest.mkdir(parents=True, exist_ok=True)
            for s in entries:
                shutil.move(str(staging / pid / f"{s['id']}.webp"), str(dest / f"{s['id']}.webp"))
            prov_path = sl.ROOT / "provenance" / f"{pid}.json"
            prov_path.parent.mkdir(exist_ok=True)
            old = json.loads(prov_path.read_text(encoding="utf-8")) if prov_path.exists() else {}
            old.update(prov)
            prov_path.write_text(json.dumps(old, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            pack["version"] += 1
            pack["stickers"] = sorted(pack["stickers"] + entries, key=lambda s: s["id"])
            if all(p["id"] != pid for p in index["packs"]):
                index["packs"].append(pack)
            print(f"{pid}: added {len(entries)} sticker(s), now version {pack['version']}")
        index["packs"].sort(key=lambda p: p["id"])
        sl.write_index_atomic(index)
        return 0
    except Exception as e:  # noqa: BLE001 - report and leave the tree as it was
        print(f"Build failed, nothing changed: {e}")
        return 1
    finally:
        shutil.rmtree(staging, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
