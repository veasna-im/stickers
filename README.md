# veasna-im/stickers

**The built-in sticker packs shared by Veasna Messenger (Lite) and Nokor IM.** Both apps bundle
the release packs from this repository, so a built-in sticker shows instantly in either app, with
no download.

## How apps use these files

A sticker message carries a small reference, never the image itself:

```
sticker { src, pack, id, sha256, size, w, h, emoji, kind }
```

For a built-in sticker `src` is `builtin`, `pack` and `id` name an entry in [`index.json`](index.json),
and `sha256` is the SHA-256 of the exact file bytes. A receiving app takes the file from its
bundle and checks it against `sha256`; every other source of sticker files (a server, a relay, a
LAN agent) is checked the same way, so no source has to be trusted. The wire format is in
veasna-core `PROTOCOL.md`.

## The contract

- Every sticker is a **static WebP**: one side exactly **512 px**, the other at most 512 px,
  transparency allowed, at most **256 KB**. (Animated stickers will come as Lottie/TGS later.)
- **Published files never change.** A sticker id, once in a pack, keeps its path, bytes, size and
  hash forever, and is never removed. New art gets a new id. The build script skips existing ids,
  and CI compares every change against the protected `main` branch: only additions pass.
- Each pack has a `version` that only goes up; each sticker records the version it was `added_in`.
- Only packs with `"release": true` may be bundled or served. Their licence is confirmed and
  their credit line is in the pack (`credit`, `licence`, `licence_url`).
- The same sticker id may exist in several packs (the same emoji drawn in different styles).

### `index.json` (format 2)

| Field | Meaning |
|---|---|
| `packs[].id` | Short safe name (`a-z0-9_`) |
| `packs[].version` | Goes up with every addition |
| `packs[].title` | `{ "en": …, "km": … }` |
| `packs[].release` | Apps may bundle and serve it |
| `packs[].licence`, `licence_url`, `credit` | Licence facts and the line apps show in About → Licences |
| `packs[].source` | Upstream repository and the **pinned commit** new stickers are built from |
| `packs[].icon` | The sticker id used as the pack's icon |
| `packs[].kind` | `webp` |
| `stickers[].id`, `file`, `sha256`, `size`, `w`, `h` | Fixed forever once published |
| `stickers[].emoji` | 1–3 emoji; the first is the sticker's main emoji |
| `stickers[].keywords` | `{ "en": [...], "km": [...] }` for search |
| `stickers[].added_in` | The pack version that added it |

`provenance/<pack>.json` records, for every sticker, the upstream path and commit, the source
file's SHA-256, the encoder version, the quality the build chose and the flags, so anyone can
rebuild a file and get the same bytes.

## Packs

| Pack | Style | Count | Licence | Released |
|---|---|---|---|---|
| `fluent3d` | Microsoft Fluent 3D | 64 | MIT | Yes |
| `noto3d` | Google Noto 3D | 64 | Unconfirmed (repository is OFL-1.1; the 3D renders carry no licence of their own) | **No**, kept until Google states a licence |

## Adding stickers

1. Add a line to `STICKERS` in [`scripts/build_packs.py`](scripts/build_packs.py) (new id, emoji,
   English and Khmer keywords, upstream names).
2. Run `python3 scripts/build_packs.py` (needs `cwebp` on PATH). It checks the tree first, builds
   only the missing stickers from each pack's pinned commit into a staging folder, and publishes
   files, provenance and the index together only if every new sticker succeeded.
3. Run `python3 scripts/verify.py` and `python3 -m unittest discover -s tests`.

Keywords and titles may be improved at any time (raise the pack `version`); files may not.

## Licences

The scripts and `index.json` are under the [MIT licence](LICENSE). Each pack's art keeps its own
licence: see [LICENSES/NOTICE.md](LICENSES/NOTICE.md). Apps show each released pack's credit
line and the full notice text in About → Licences.
