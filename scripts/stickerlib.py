"""Shared helpers for the sticker pack scripts: index loading, hashing and WebP header checks.

Standard library only, so the build and the CI verifier run anywhere Python 3.9+ runs.
"""
import hashlib
import json
import pathlib
import re
import struct

ROOT = pathlib.Path(__file__).resolve().parent.parent
INDEX = ROOT / "index.json"
FORMAT = 2

# Limits of the pack contract (README "The contract").
SIDE = 512                  # one side exactly 512 px, the other at most 512 px
STATIC_MAX = 256 * 1024     # a static sticker file, in bytes
SAFE_ID = re.compile(r"^[a-z0-9][a-z0-9_]{0,63}$")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_index(root: pathlib.Path = None) -> dict:
    path = (root or ROOT) / "index.json"
    if not path.exists():
        return {"format": FORMAT, "packs": []}
    return json.loads(path.read_text(encoding="utf-8"))


def dump_index(index: dict) -> str:
    return json.dumps(index, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def write_index_atomic(index: dict, root: pathlib.Path = None) -> None:
    """Write index.json in one step: a reader sees the old file or the new one, never a mix."""
    root = root or ROOT
    tmp = root / "index.json.tmp"
    tmp.write_text(dump_index(index), encoding="utf-8")
    tmp.replace(root / "index.json")


def webp_info(data: bytes) -> dict:
    """Read a WebP file's canvas size and whether it is animated, from its headers only, so a
    hostile file is never decoded. Raises ValueError on anything that isn't a well-formed WebP."""
    if len(data) < 30 or data[0:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise ValueError("not a WebP file")
    riff_size = struct.unpack("<I", data[4:8])[0]
    if riff_size + 8 != len(data):
        raise ValueError("RIFF size does not match the file size")
    pos, w, h, animated, alpha = 12, None, None, False, False
    seen = []
    while pos + 8 <= len(data):
        tag = data[pos:pos + 4]
        size = struct.unpack("<I", data[pos + 4:pos + 8])[0]
        body = data[pos + 8:pos + 8 + size]
        if len(body) != size:
            raise ValueError("truncated chunk")
        seen.append(tag)
        if tag == b"VP8X":
            flags = body[0]
            animated = bool(flags & 0x02)
            alpha = bool(flags & 0x10)
            w = 1 + int.from_bytes(body[4:7], "little")
            h = 1 + int.from_bytes(body[7:10], "little")
        elif tag == b"VP8L" and w is None:
            if body[0] != 0x2F:
                raise ValueError("bad VP8L signature")
            bits = int.from_bytes(body[1:5], "little")
            w = (bits & 0x3FFF) + 1
            h = ((bits >> 14) & 0x3FFF) + 1
            alpha = bool((bits >> 28) & 1)
        elif tag == b"VP8 " and w is None:
            if body[3:6] != b"\x9d\x01\x2a":
                raise ValueError("bad VP8 start code")
            w = struct.unpack("<H", body[6:8])[0] & 0x3FFF
            h = struct.unpack("<H", body[8:10])[0] & 0x3FFF
        elif tag in (b"ANIM", b"ANMF"):
            animated = True
        pos += 8 + size + (size & 1)
    if pos != len(data):
        raise ValueError("trailing bytes after the last chunk")
    if w is None:
        raise ValueError("no image chunk")
    return {"w": w, "h": h, "animated": animated, "alpha": alpha, "chunks": [c.decode("latin-1") for c in seen]}


def check_sticker_bytes(data: bytes) -> dict:
    """The contract for a static sticker file. Returns its info or raises ValueError."""
    if len(data) > STATIC_MAX:
        raise ValueError(f"{len(data)} bytes, over {STATIC_MAX}")
    info = webp_info(data)
    if info["animated"]:
        raise ValueError("animated WebP is not a static sticker")
    if not (1 <= info["w"] <= SIDE and 1 <= info["h"] <= SIDE) or max(info["w"], info["h"]) != SIDE:
        raise ValueError(f"{info['w']}x{info['h']}: one side must be {SIDE} px and the other at most {SIDE}")
    return info


def release_packs(index: dict) -> list:
    """Packs the apps may bundle and serve (licence confirmed)."""
    return [p for p in index.get("packs", []) if p.get("release")]
