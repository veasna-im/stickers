#!/usr/bin/env python3
"""Build the shared sticker packs for Veasna Messenger Lite and Nokor IM.

Implements the pack contract in nokor-im/nokor#291 and veasna-im/veasna-desktop#45:
every sticker is a transparent WebP (static, <= 512 px, <= 100 KB) with a fixed
SHA-256 recorded in index.json, so both apps recognise each other's stickers with
no protocol change. Deterministic: sorted output, stable files.

Usage:  python3 scripts/build_packs.py [--only fluent3d][--only noto3d]
Requires: cwebp on PATH (version is recorded in index.json).
"""
import argparse
import hashlib
import json
import pathlib
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
PACKS = ROOT / "packs"
SIZE = 512
QUALITY = 88
STATIC_MAX = 100 * 1024  # owner-agreed cap for a static sticker
FLUENT_BASE = "https://raw.githubusercontent.com/microsoft/fluentui-emoji/main/assets"
NOTO_BASE = "https://raw.githubusercontent.com/googlefonts/noto-emoji/main/3D/png/512"

# (sticker_id, emoji, keywords, fluent_asset_dir, noto_codepoints or None)
# sticker_id == the Fluent asset dir, snake_cased; the Noto file is emoji_u<cp>[_<cp>].png.
STICKERS = [
    ("grinning_face", "😀", ["grin", "happy"], "Grinning face", "1f600"),
    ("grinning_face_with_big_eyes", "😃", ["happy", "joy"], "Grinning face with big eyes", "1f603"),
    ("grinning_face_with_smiling_eyes", "😄", ["happy", "smile"], "Grinning face with smiling eyes", "1f604"),
    ("beaming_face_with_smiling_eyes", "😁", ["beam", "grin"], "Beaming face with smiling eyes", "1f601"),
    ("grinning_squinting_face", "😆", ["laugh", "lol"], "Grinning squinting face", "1f606"),
    ("smiling_face_with_smiling_eyes", "😊", ["blush", "happy"], "Smiling face with smiling eyes", "1f60a"),
    ("face_savoring_food", "😋", ["yum", "tasty"], "Face savoring food", "1f60b"),
    ("zany_face", "🤪", ["crazy", "goofy"], "Zany face", "1f92a"),
    ("winking_face", "😉", ["wink"], "Winking face", "1f609"),
    ("star_struck", "🤩", ["star", "excited"], "Star-struck", "1f929"),
    ("smiling_face_with_hearts", "🥰", ["love", "hearts"], "Smiling face with hearts", "1f970"),
    ("smiling_face_with_heart_eyes", "😍", ["love", "adore"], "Smiling face with heart-eyes", "1f60d"),
    ("face_blowing_a_kiss", "😘", ["kiss", "love"], "Face blowing a kiss", "1f618"),
    ("face_with_tongue", "😛", ["tongue", "playful"], "Face with tongue", "1f61b"),
    ("squinting_face_with_tongue", "😜", ["wink", "crazy"], "Squinting face with tongue", "1f61c"),
    ("rolling_on_the_floor_laughing", "🤣", ["rofl", "laugh"], "Rolling on the floor laughing", "1f923"),
    ("face_with_tears_of_joy", "😂", ["lol", "cry-laugh"], "Face with tears of joy", "1f602"),
    ("face_with_rolling_eyes", "🙄", ["eyeroll"], "Face with rolling eyes", "1f644"),
    ("face_with_open_mouth", "😮", ["wow", "surprise"], "Face with open mouth", "1f62e"),
    ("astonished_face", "😲", ["shock", "wow"], "Astonished face", "1f632"),
    ("flushed_face", "😳", ["blush", "oops"], "Flushed face", "1f633"),
    ("pleading_face", "🥺", ["please", "puppy-eyes"], "Pleading face", "1f97a"),
    ("crying_face", "😢", ["cry", "sad"], "Crying face", "1f622"),
    ("loudly_crying_face", "😭", ["sob", "cry"], "Loudly crying face", "1f62d"),
    ("face_screaming_in_fear", "😱", ["scream", "shock"], "Face screaming in fear", "1f631"),
    ("confounded_face", "😖", ["confused", "ugh"], "Confounded face", "1f616"),
    ("pouting_face", "😡", ["angry", "mad"], "Pouting face", "1f621"),
    ("sleeping_face", "😴", ["sleep", "zzz"], "Sleeping face", "1f634"),
    ("face_with_medical_mask", "😷", ["mask", "sick"], "Face with medical mask", "1f637"),
    ("thinking_face", "🤔", ["think", "hmm"], "Thinking face", "1f914"),
    ("smirking_face", "😏", ["smirk", "sly"], "Smirking face", "1f60f"),
    ("unamused_face", "😒", ["meh", "unimpressed"], "Unamused face", "1f612"),
    ("shushing_face", "🤫", ["shh", "quiet"], "Shushing face", "1f92b"),
    ("face_with_hand_over_mouth", "🤭", ["oops", "giggle"], "Face with hand over mouth", "1f92d"),
    ("hot_face", "🥵", ["hot", "heat"], "Hot face", "1f975"),
    ("cold_face", "🥶", ["cold", "freeze"], "Cold face", "1f976"),
    ("exploding_head", "🤯", ["mind-blown", "shock"], "Exploding head", "1f92f"),
    ("partying_face", "🥳", ["party", "celebrate"], "Partying face", "1f973"),
    ("thumbs_up", "👍", ["like", "ok"], "Thumbs up", "1f44d"),
    ("thumbs_down", "👎", ["dislike", "no"], "Thumbs down", "1f44e"),
    ("ok_hand", "👌", ["ok", "perfect"], "Ok hand", "1f44c"),
    ("crossed_fingers", "🤞", ["luck", "hope"], "Crossed fingers", "1f91e"),
    ("clapping_hands", "👏", ["clap", "bravo"], "Clapping hands", "1f44f"),
    ("raised_hands", "🙌", ["hooray", "celebrate"], "Raising hands", "1f64c"),
    ("folded_hands", "🙏", ["thanks", "pray"], "Folded hands", "1f64f"),
    ("flexed_biceps", "💪", ["strong", "muscle"], "Flexed biceps", "1f4aa"),
    ("waving_hand", "👋", ["hi", "bye"], "Waving hand", "1f44b"),
    ("red_heart", "❤", ["love", "heart"], "Red heart", "2764"),
    ("broken_heart", "💔", ["heartbreak", "sad"], "Broken heart", "1f494"),
    ("sparkling_heart", "💖", ["love", "sparkle"], "Sparkling heart", "1f496"),
    ("fire", "🔥", ["fire", "lit"], "Fire", "1f525"),
    ("sparkles", "✨", ["sparkle", "shiny"], "Sparkles", "2728"),
    ("hundred_points_symbol", "💯", ["hundred", "perfect"], "Hundred points", "1f4af"),
    ("party_popper", "🎉", ["party", "celebrate"], "Party popper", "1f389"),
    ("rocket", "🚀", ["rocket", "launch"], "Rocket", "1f680"),
    ("trophy", "🏆", ["win", "trophy"], "Trophy", "1f3c6"),
    ("1st_place_medal", "🥇", ["gold", "first"], "1st place medal", "1f947"),
    ("bouquet", "💐", ["flowers", "congrats"], "Bouquet", "1f490"),
    ("dog_face", "🐶", ["dog", "puppy"], "Dog face", "1f436"),
    ("cat_face", "🐱", ["cat", "kitty"], "Cat face", "1f431"),
    ("panda", "🐼", ["panda"], "Panda", "1f43c"),
    ("pizza", "🍕", ["pizza", "food"], "Pizza", "1f355"),
    ("birthday_cake", "🎂", ["cake", "birthday"], "Birthday cake", "1f382"),
    ("hot_beverage", "☕", ["coffee", "tea"], "Hot beverage", "2615"),
]


def fetch(url: str, attempts: int = 3) -> bytes:
    """GET with retries: the CDN answers 404 to some of a burst of first-time requests."""
    last = None
    for i in range(attempts):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "veasna-stickers-build/1"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            last = e
            if e.code != 404:
                raise
            time.sleep(1.0 + i)
    raise last


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def to_webp(png: bytes, out: pathlib.Path) -> bytes:
    """PNG bytes -> normalized transparent WebP (<= 512 px, <= STATIC_MAX). Deterministic
    for a fixed cwebp version; the version is recorded in index.json."""
    tmp_png = out.with_suffix(".tmp.png")
    tmp_png.write_bytes(png)
    try:
        for q in (QUALITY, 80, 72):
            subprocess.run(
                ["cwebp", "-quiet", "-q", str(q), "-resize", str(SIZE), "0",
                 "-metadata", "none", str(tmp_png), "-o", str(out)],
                check=True, capture_output=True,
            )
            data = out.read_bytes()
            if len(data) <= STATIC_MAX:
                return data
        raise RuntimeError(f"{out.name}: cannot reach {STATIC_MAX} bytes")
    finally:
        tmp_png.unlink(missing_ok=True)


def cwebp_version() -> str:
    out = subprocess.run(["cwebp", "-version"], check=True, capture_output=True, text=True)
    return out.stdout.strip().splitlines()[0]


def build_fluent(entries) -> dict:
    stickers, failures = [], []
    for sticker_id, emoji, keywords, asset_dir, _cp in entries:
        q = urllib.parse.quote(asset_dir)
        snake = asset_dir.lower().replace(" ", "_")
        # No-skin-tone assets: <dir>/3D/<snake>_3d.png. Skin-tone assets (hands): the same under
        # Default/ with a _default suffix.
        urls = [f"{FLUENT_BASE}/{q}/3D/{snake}_3d.png",
                f"{FLUENT_BASE}/{q}/Default/3D/{snake}_3d_default.png"]
        try:
            data = None
            for url in urls:
                try:
                    data = to_webp(fetch(url), PACKS / "fluent3d" / f"{sticker_id}.webp")
                    break
                except urllib.error.HTTPError:
                    continue
            if data is None:
                raise RuntimeError("all source paths 404")
            stickers.append({"id": sticker_id, "emoji": [emoji], "keywords": keywords,
                             "file": f"packs/fluent3d/{sticker_id}.webp",
                             "size": len(data), "sha256": sha256(data)})
        except Exception as e:
            failures.append(f"fluent3d/{sticker_id}: {e}")
    return {"stickers": stickers, "failures": failures}


def build_noto(entries) -> dict:
    stickers, failures = [], []
    for sticker_id, emoji, keywords, _dir, cp in entries:
        if not cp:
            continue
        url = f"{NOTO_BASE}/emoji_u{cp}.png"
        try:
            data = to_webp(fetch(url), PACKS / "noto3d" / f"{sticker_id}.webp")
            stickers.append({"id": sticker_id, "emoji": [emoji], "keywords": keywords,
                             "file": f"packs/noto3d/{sticker_id}.webp",
                             "size": len(data), "sha256": sha256(data)})
        except Exception as e:
            failures.append(f"noto3d/{sticker_id}: {e}")
    return {"stickers": stickers, "failures": failures}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["fluent3d", "noto3d"])
    args = ap.parse_args()

    (PACKS / "fluent3d").mkdir(parents=True, exist_ok=True)
    (PACKS / "noto3d").mkdir(parents=True, exist_ok=True)

    packs, all_failures = [], []
    if args.only in (None, "fluent3d"):
        r = build_fluent(STICKERS)
        packs.append({"id": "fluent3d", "title": "Fluent 3D", "animated": False,
                      "licence": "MIT", "source": "microsoft/fluentui-emoji (3D)",
                      "stickers": sorted(r["stickers"], key=lambda s: s["id"])})
        all_failures += r["failures"]
    if args.only in (None, "noto3d"):
        r = build_noto(STICKERS)
        packs.append({"id": "noto3d", "title": "Noto 3D", "animated": False,
                      "licence": "Apache-2.0 (images; font OFL-1.1)", "source": "googlefonts/noto-emoji (3D renders)",
                      "stickers": sorted(r["stickers"], key=lambda s: s["id"])})
        all_failures += r["failures"]

    index = {"format": 1, "toolchain": {"cwebp": cwebp_version()}, "packs": packs}
    out = ROOT / "index.json"
    out.write_text(json.dumps(index, ensure_ascii=False, sort_keys=True, indent=2) + "\n")

    for p in packs:
        total = sum(s["size"] for s in p["stickers"])
        print(f'{p["id"]}: {len(p["stickers"])} stickers, {total // 1024} KiB total')
    if all_failures:
        print("FAILURES:")
        for f in all_failures:
            print(" -", f)
        return 1
    print("index.json written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
