"""Turns your big originals into web-sized photos, organised in albums,
and makes sure the whole 'site' folder stays under a size budget (default 40 MB).

Usage:  pip install pillow   then   python prepare_photos.py

Structure:  originals/<album name>/photo1.jpg ...   (one folder per album)
- Number prefixes set the order and are hidden: "01 Concerts", "02 Events".
- A photo whose name starts with "cover" is used as the album thumbnail,
  otherwise the first photo is used.
- Photos placed directly in 'originals' go into an album called "כללי".
- If both "IMG_1.jpg" and "IMG_1 Edited.jpg" exist, only the Edited one is used.

The script tries quality levels from best to smallest and picks the best one that
fits the budget. If even the smallest doesn't fit, it tells you how many photos to remove.
Upload the contents of the 'site' folder to Netlify (never the originals)."""
import json, re, shutil, io
from pathlib import Path
from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = None
BUDGET_MB = 40                        # Netlify Drop works best under ~50 MB total; lower it if you want
src, site = Path("originals"), Path("site")
out = site / "photos"
exts = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".jfif"}

# (full max px, full quality, thumb max px, thumb quality) - best first
PRESETS = [
    (1600, 80, 600, 75),
    (1400, 75, 500, 72),
    (1280, 70, 450, 70),
    (1100, 65, 400, 65),
    (960, 60, 360, 60),
    (800, 55, 320, 55),
]


ignored, dupes = {}, [0]


def files_in(d, deep=True):
    allf = sorted(f for f in (d.rglob("*") if deep else d.iterdir()) if f.is_file())
    for f in allf:
        if f.suffix.lower() not in exts:
            ignored[f.suffix.lower() or "(no extension)"] = ignored.get(f.suffix.lower() or "(no extension)", 0) + 1
    fs = [f for f in allf if f.suffix.lower() in exts]
    stems = {f.parent / f.stem for f in fs}
    # drop the un-edited original when an "<name> Edited" version exists
    keep = [f for f in fs if not any(str(s).startswith(str(f.parent / f.stem) + " Edited") for s in stems)]
    dupes[0] += len(fs) - len(keep)
    return keep


def clean(n):
    return re.sub(r"^\d+[\s._-]+", "", n)


def encode(im, px, q):
    im = im.copy()
    im.thumbnail((px, px))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=q, optimize=True, progressive=True)
    return b.getvalue(), im.size


def load(f):
    im = Image.open(f)
    im.draft("RGB", (1700, 1700))      # fast decode of huge JPEGs
    return ImageOps.exif_transpose(im).convert("RGB")


# folder names on the site are plain ASCII (album-1, album-2...) so zips/uploads never garble Hebrew names;
# the real (Hebrew) album name is still shown on the site.
sources = [(f"album-{i}", clean(d.name), files_in(d))
           for i, d in enumerate([d for d in sorted(src.iterdir()) if d.is_dir()], 1)]
root = files_in(src, deep=False)
if root:
    sources.append(("general", "כללי", root))
all_files = [f for _, _, fs in sources for f in fs]
if not all_files:
    raise SystemExit("No photos found in 'originals'.")

# size of everything else in the site folder (html, fonts...) counts toward the budget
other = sum(p.stat().st_size for p in site.rglob("*")
            if p.is_file() and out not in p.parents and p.name != "photos.json") if site.exists() else 0
budget = BUDGET_MB * 1024 * 1024 - other - 60_000          # 60KB for photos.json + safety
for _, t, fs in sources:
    print(f"  album '{t}': {len(fs)} photos")
if dupes[0]:
    print(f"  (skipped {dupes[0]} un-edited originals that have an 'Edited' version)")
if ignored:
    print("  !! ignored files (not a supported photo type): " + ", ".join(f"{n} x {e}" for e, n in ignored.items()))
print(f"{len(all_files)} photos, budget for photos: {budget/1e6:.1f} MB (other site files: {other/1e6:.2f} MB)")

# 1) find the best preset that fits
chosen = None
for pre in PRESETS:
    total = 0
    for f in all_files:
        im = load(f)
        total += len(encode(im, pre[0], pre[1])[0]) + len(encode(im, pre[2], pre[3])[0])
        if total > budget:
            break
    print(f"  preset {pre}: {'too big' if total > budget else f'{total/1e6:.1f} MB OK'}")
    if total <= budget:
        chosen = pre
        break
if not chosen:
    chosen = PRESETS[-1]
    print("\n!! Even the smallest preset is over budget. Writing it anyway - remove some photos and run again.")

# 2) write the files
if out.exists():
    shutil.rmtree(out)
albums = []
for folder, title, files in sources:
    full_d, thumb_d = out / folder / "full", out / folder / "thumb"
    full_d.mkdir(parents=True, exist_ok=True)
    thumb_d.mkdir(parents=True, exist_ok=True)
    photos = []
    for f in files:
        name = f.stem + ".jpg"
        try:
            im = load(f)
            fb, _ = encode(im, chosen[0], chosen[1])
            tb, (w, h) = encode(im, chosen[2], chosen[3])
            (full_d / name).write_bytes(fb)
            (thumb_d / name).write_bytes(tb)
            photos.append({"name": name, "w": w, "h": h})
        except Exception as e:
            print("SKIPPED", f.name, e)
    if not photos:
        continue
    cover = next((p["name"] for p in photos if p["name"].lower().startswith("cover")), photos[0]["name"])
    albums.append({"name": title, "folder": folder, "cover": cover, "photos": photos})

Path(site / "photos.json").write_text(json.dumps({"albums": albums}, ensure_ascii=False), encoding="utf-8")
size = sum(p.stat().st_size for p in site.rglob("*") if p.is_file())
print(f"\n{len(albums)} albums, {sum(len(a['photos']) for a in albums)} photos")
print(f"Total size of 'site' folder: {size/1e6:.2f} MB  ({'OK' if size <= BUDGET_MB*1024*1024 else 'OVER BUDGET - remove some photos'})")
