# veasna-im/stickers

**The shared sticker packs for Veasna Messenger Lite and Nokor IM** (nokor-im/nokor #291,
veasna-im/veasna-desktop #45). Both apps ship these exact files, so a sticker sent from one app is
recognised by the other with **no protocol change**: a sticker is just an image message, and the
receiver matches the file's **SHA-256** against [`index.json`](index.json).

## The contract

- Every sticker is a transparent **WebP**, longest side ≤ **512 px**, ≤ **100 KB** (static).
  (Animated: ≤ 3 s, ≤ 256 KB — pack reserved, see TODO.)
- `index.json` records, per sticker: `id`, `emoji` (1–3), `keywords`, `file`, `size`, `sha256`.
  Keys and entries are sorted; the build is deterministic for the recorded toolchain, so hashes
  never change once published.
- Apps bundle a starter set (these files) and can download more of a pack on demand from this
  repo — always verified against `index.json` by size + SHA-256.
- The same sticker `id` exists in every pack that has it (same emoji and keywords across styles).
- A future `sticker { pack_id, sticker_id, emoji }` wire hint (for custom packs) is **additive**
  and will be specified in veasna-core `PROTOCOL.md` first, then Nokor. Nothing in this repo
  requires it.

## Packs

| Pack | Style | Count | Licence | Source |
|---|---|---|---|---|
| `fluent3d` | Microsoft Fluent 3D | 64 | MIT | [microsoft/fluentui-emoji](https://github.com/microsoft/fluentui-emoji) |
| `noto3d` | Google Noto 3D | 64 | Apache-2.0 (images; font OFL-1.1) | [googlefonts/noto-emoji](https://github.com/googlefonts/noto-emoji) 3D renders |
| `noto-animated` | Google Noto Animated | — (TODO) | CC BY 4.0 | not on GitHub yet; needs a distributable animated source |

## Rebuild

```bash
python3 scripts/build_packs.py     # downloads sources, normalizes via cwebp, writes packs/ + index.json
```

Requires `cwebp` on PATH (the version used is recorded in `index.json` → `toolchain`). Downloads
retry transient CDN 404s. Adding a sticker: append an entry to `STICKERS` in
`scripts/build_packs.py` (id, emoji, keywords, sources) and rebuild — existing files are unchanged
byte for byte, so existing hashes stay valid.

## Licences

See [LICENSES/NOTICE.md](LICENSES/NOTICE.md). Apps must keep the credit lines in Settings →
About → Licences.
