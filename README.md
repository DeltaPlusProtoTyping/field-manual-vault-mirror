# Field Manual Vault offline mirror

Scripts that turn the [T.REX ARMS Field Manual Vault](https://www.trex-arms.com/field-manual-vault/)
into three offline formats:

- an **Obsidian vault**: one note per chapter with prev/next links, an overview note per
  publication (editions, citations, cited-by, related), index notes by function, branch,
  type and collection, and in-text links between publications;
- a **Kiwix ZIM** (full, or text-only "lite") with built-in full-text search, for phones,
  tablets, a Raspberry Pi or `kiwix-serve`;
- an **SQLite FTS5 search DB** with section-level hits.

There is also a small Android reader app (`android/`) that opens the ZIM.

No vault content is included here, only the code. Everything is built from the public
EPUBs.

## Pipeline

```
pip install -r requirements.txt
python crawl.py all        # sitemap -> metadata -> EPUBs        (data/raw/)
python convert.py          # EPUBs -> Obsidian vault + images    (data/vault/, data/build/)
python dedupe.py           # keep one copy of identical images
python verify.py           # every image link resolves (must say broken 0)
python search.py build     # -> data/fmv.sqlite
python zim.py              # -> data/FieldManualVault.zim
python zim.py --no-images  # text-only lite ZIM
```

Set `FMV_ROOT` to put the data somewhere other than `./data`. Every step is resumable.
To pick up new or corrected publications, run `python crawl.py all` again, then
`python convert.py --force`. Images already encoded are reused, and only new or replaced
EPUBs get re-encoded.

The crawler reads `sitemap-vault.xml`, the normal publication pages and the public file
host. It stays away from everything robots.txt disallows (`/api/`, `__data.json`, query
listings). It uses 3–4 threads with retries and backoff.

## Images

All images go through `convert.encode_image`:

1. Scale down to at most **1000 px** on the longest side.
2. Try AVIF at increasing quality and keep the smallest one that passes two SSIM gates
   against the scaled image: 0.985 overall and 0.98 on line and text areas.
3. Gray line art can instead become lossless WebP with 4–32 gray levels, if that is
   smaller and still passes the gates.

`dedupe.py` then md5-hashes every image and keeps one copy of each, rewriting the embeds
that pointed at the others. Repeated material, like hand signal and symbol appendices,
logos and covers, is stored once.

Results on the original 4,215-publication vault (324,707 images):

| Stage | Full ZIM |
|---|---|
| Original images | 21.14 GB |
| Dedupe (21,002 duplicate copies, 1.33 GB) + 1000 px cap + re-encode | 12.80 GB |
| AVIF with SSIM gating (WebP for gray line art) | 8.06 GB |

Every image link was verified to resolve after each step. The output is **not
lossless**: it is meant for reading on screens, and the 1000 px cap accounts for a large
share of the savings. Keep the EPUBs or PDFs if you need full resolution.

## Windows note

libzim's Windows writer can store wrong offsets past 2 GiB, which breaks large ZIMs.
`zim.py` runs `zimfix.py` after writing to recompute the offsets, pointer lists and MD5,
then checks the file. `python zimfix.py FILE.zim` only checks a file and changes nothing.

On Windows the multiprocessing pool in `convert.py` has occasionally stalled near the end
of a long run with every worker idle. If that happens, stop it and run `python convert.py`
without `--force`: it converts only the manuals that are missing.

## Android app

`android/` is a Kotlin/Compose reader built on libkiwix:

- search titles as you type, or press Search for full text
- bookmarks and recents
- find in page
- reopens each chapter where you stopped reading
- text size slider
- light, dark and **red night mode** (dim red on black, with inverted diagrams)
- a search bar that slides away while you read and returns when you scroll up

Get the signed APK from [Releases](../../releases), or build it with `./gradlew assembleDebug`.
Open `FieldManualVault.zim` from the app, or copy it to
`Android/data/com.fieldmanualvault/files/` on the phone and the app finds it by itself.

Pushing a `v*` tag runs `.github/workflows/android-release.yml`, which builds and signs the
APK and attaches it to a release. It needs two repo secrets: `FMV_KEYSTORE_B64` (the
keystore, base64) and `FMV_KEYSTORE_PASSWORD`.

## License

MIT for the code. The manuals themselves come from the Field Manual Vault; see their
site for terms.
