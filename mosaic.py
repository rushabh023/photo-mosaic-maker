"""Photo Mosaic Maker.

Rebuild one photo out of many small photos.
- Pick a main photo.
- Optionally pick a folder of tile photos, or download random photos.
  Without either, the main photo itself is used as every tile.
- Choose how many tiles across, click Create, then Save.
"""

import json
import os
import queue
import random
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import numpy as np
from PIL import Image, ImageOps, ImageTk

try:  # iPhone photos (HEIC/HEIF)
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    pass

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".bmp", ".webp", ".gif", ".tif", ".tiff", ".heic", ".heif")
QUALITY = {  # saved mosaic is about this many pixels on its long side
    "Normal (6,000 px)": 6000,
    "HD (10,000 px)": 10000,
    "Ultra HD (14,000 px)": 14000,
}
DEFAULT_QUALITY = "HD (10,000 px)"
MIN_TILE_PX, MAX_TILE_PX = 80, 400  # sharpness limits for each small photo
RANDOM_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "random_photos")
RANDOM_COUNT = 300  # default number of photos to download
NO_DOWNLOAD = "None (use my photo itself)"
ANY_TOPIC = "Any (random)"
# Photo types offered in the menu -> Wikimedia Commons category of quality photos.
# Any other word can be typed in; it is looked up as a category, then searched.
PHOTO_TYPES = {
    NO_DOWNLOAD: None,
    ANY_TOPIC: None,
    "Flowers": "Quality images of flowers",
    "Nature & landscapes": "Quality images of landscapes",
    "Animals": "Quality images of animals",
    "Birds": "Quality images of birds",
    "Cats": "Quality images of cats",
    "Dogs": "Quality images of dogs",
    "Horses": "Quality images of horses",
    "Butterflies": "Quality images of Lepidoptera",
    "Beach & sea": "Quality images of beaches",
    "Mountains": "Quality images of mountains",
    "Lakes": "Quality images of lakes",
    "Waterfalls": "Quality images of waterfalls",
    "Sky & sunset": "Quality images of sunsets",
    "Snow & winter": "Quality images of snow",
    "Trees & forest": "Quality images of trees",
    "City": "Quality images of cityscapes",
    "Architecture": "Quality images of architecture",
    "Castles": "Quality images of castles",
    "Food": "Quality images of food",
    "Cars": "Quality images of automobiles",
    "Boats & ships": "Quality images of ships",
    "People": "Quality images of people",
}
PHOTO_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff")
WIKI_API = "https://commons.wikimedia.org/w/api.php"
HTTP_HEADERS = {"User-Agent": "PhotoMosaicMaker/1.0 (personal photo mosaic app)"}
RANDOM_PX = 400  # downloaded random photos are this size (square)
PREVIEW_PX = 2400
MAX_TILE_PHOTOS = 1000  # cap on tile photos loaded from a folder


# ---------------------------------------------------------------- core logic

GRID = 3  # each tile is matched on a GRID x GRID pattern of colours, not one average


def signature(img):
    """GRID x GRID colour pattern of an image, as a flat vector."""
    small = img.resize((GRID, GRID), Image.Resampling.BOX)
    return np.asarray(small, dtype=np.float32).reshape(-1)


def load_tiles(folder, tile_px, progress=None):
    """Load square tile photos from a folder."""
    files = [f for f in sorted(os.listdir(folder)) if f.lower().endswith(IMAGE_EXTS)]
    files = files[:MAX_TILE_PHOTOS]
    tiles = []
    for i, name in enumerate(files):
        try:
            with Image.open(os.path.join(folder, name)) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                tiles.append(ImageOps.fit(im, (tile_px, tile_px), Image.Resampling.LANCZOS))
        except Exception:
            pass  # skip unreadable files
        if progress:
            progress(f"Loading tile photos… {i + 1}/{len(files)}")
    return tiles


class TileSet:
    """Tile photos plus mirrored copies, with their colour patterns."""

    def __init__(self, images):
        self.arrays = [np.asarray(im, dtype=np.float32) for im in images]
        sigs = []
        for im in images:
            sig = signature(im)
            sigs.append(sig)
            sigs.append(sig.reshape(GRID, GRID, 3)[:, ::-1].reshape(-1))  # mirrored
        self.sigs = np.stack(sigs)                       # (2N, GRID*GRID*3)
        self.sig_norm = (self.sigs ** 2).sum(axis=1)

    def __len__(self):
        return len(self.sigs)

    def pixels(self, idx):
        arr = self.arrays[idx // 2]
        return arr[:, ::-1] if idx % 2 else arr

    def distances(self, cells):
        """Squared distance from each cell pattern (rows) to every tile."""
        return (cells ** 2).sum(axis=1)[:, None] - 2 * cells @ self.sigs.T + self.sig_norm


def fit_tile(tile, tile_sig, cell_sig, strength):
    """Shift a tile's colours toward the original photo's colour pattern there.

    The correction is a smooth GRID x GRID gradient, so the small photo keeps
    its own detail while its light and dark areas follow the original photo."""
    if strength <= 0:
        return tile
    size = tile.shape[1], tile.shape[0]
    diff = ((cell_sig - tile_sig) * strength).reshape(GRID, GRID, 3)
    chans = [np.asarray(Image.fromarray(np.ascontiguousarray(diff[:, :, c]), mode="F")
                        .resize(size, Image.Resampling.BILINEAR)) for c in range(3)]
    return tile + np.dstack(chans)


def _fetch_all(urls, folder, progress, label):
    """Download a list of image URLs into folder (a few at a time)."""
    done = [0]
    lock = threading.Lock()

    def fetch(item):
        i, url = item
        try:
            data = _open_url(url)
            with open(os.path.join(folder, f"photo_{i:04d}.jpg"), "wb") as f:
                f.write(data)
        except Exception:
            pass  # skip a photo that still fails after retries
        with lock:
            done[0] += 1
            if progress:
                progress(f"Downloading {label} photos… {done[0]}/{len(urls)}")

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(fetch, enumerate(urls)))


def _picsum_urls(count):
    """Random general photos from Lorem Picsum (free Unsplash photos, ~993 in total)."""
    ids = []
    for page in range(1, 12):
        url = f"https://picsum.photos/v2/list?page={page}&limit=100"
        with urllib.request.urlopen(url, timeout=20) as r:
            batch = json.load(r)
        if not batch:
            break
        ids += [item["id"] for item in batch]
    chosen = random.sample(ids, min(count, len(ids)))
    return [f"https://picsum.photos/id/{i}/{RANDOM_PX}/{RANDOM_PX}" for i in chosen]


def _open_url(url, tries=6):
    """Fetch a URL politely: when the server says "slow down" (429/503) or is
    busy, wait and try again instead of failing."""
    import urllib.error
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers=HTTP_HEADERS)
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read()
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == tries - 1:
                raise
            wait = exc.headers.get("Retry-After")
            time.sleep(min(30, int(wait)) if wait and wait.isdigit() else 2 ** attempt)
        except (urllib.error.URLError, TimeoutError):
            if attempt == tries - 1:
                raise
            time.sleep(2 ** attempt)


def _wiki_api(params, tries=6):
    """Call the Wikimedia Commons API, waiting and retrying when it is busy."""
    url = WIKI_API + "?" + urllib.parse.urlencode({**params, "format": "json"})
    for attempt in range(tries):
        data = json.loads(_open_url(url))
        if "error" not in data:
            time.sleep(0.2)  # be gentle with the free service
            return data
        time.sleep(2 ** attempt)
    raise RuntimeError("The photo library is busy. Please try again in a minute.")


def _category_titles(category, count, progress, label):
    """Collect photo file names from a category and its sub-categories."""
    want = min(count * 2, 3000)  # gather extra, then pick at random
    files, seen, todo = [], set(), [(category, 0)]
    while todo and len(files) < want and len(seen) < 400:
        cat, depth = todo.pop(0)
        if cat in seen:
            continue
        seen.add(cat)
        params = {"action": "query", "list": "categorymembers", "cmtitle": f"Category:{cat}",
                  "cmtype": "file|subcat", "cmlimit": 500}
        subcats = []
        while True:
            data = _wiki_api(params)
            for m in data.get("query", {}).get("categorymembers", []):
                if m["ns"] == 6 and m["title"].lower().endswith(PHOTO_EXTS):
                    files.append(m["title"])
                elif m["ns"] == 14 and depth < 4:
                    subcats.append((m["title"].split(":", 1)[1], depth + 1))
            if "continue" not in data or len(files) >= want:
                break
            params.update(data["continue"])
        random.shuffle(subcats)
        todo += subcats
        if progress:
            progress(f"Finding {label} photos… {len(files)} found")
    files = list(dict.fromkeys(files))
    return random.sample(files, min(count, len(files)))


def _search_titles(words, count, progress, label):
    """Search quality photos by word (Wikimedia search can be busy; retried)."""
    titles, offset = [], 0
    while len(titles) < count:
        if progress:
            progress(f"Searching for {label} photos… {len(titles)} found")
        data = _wiki_api({
            "action": "query", "list": "search", "srnamespace": 6,
            "srlimit": min(500, count - len(titles)), "sroffset": offset, "srsort": "random",
            "srsearch": f"{words} filetype:bitmap incategory:Quality_images",
        })
        hits = [h["title"] for h in data["query"]["search"]]
        titles += hits
        if not hits or "continue" not in data:
            break
        offset = data["continue"]["sroffset"]
    return titles


def _category_exists(category):
    data = _wiki_api({"action": "query", "prop": "categoryinfo",
                      "titles": f"Category:{category}"})
    page = next(iter(data["query"]["pages"].values()))
    info = page.get("categoryinfo")
    return bool(info and (info.get("files") or info.get("subcats")))


def _thumb_urls(titles, progress, label):
    urls = []
    for i in range(0, len(titles), 50):
        if progress:
            progress(f"Preparing {label} photos… {i}/{len(titles)}")
        data = _wiki_api({"action": "query", "prop": "imageinfo", "iiprop": "url",
                          "iiurlwidth": RANDOM_PX, "titles": "|".join(titles[i:i + 50])})
        for page in data["query"].get("pages", {}).values():
            info = page.get("imageinfo")
            if info and info[0].get("thumburl"):
                urls.append(info[0]["thumburl"])
    return urls


def _topic_urls(topic, count, progress):
    """Photo URLs for a menu topic or a typed word, from Wikimedia Commons
    "Quality images" (good photographs, free to use)."""
    label = topic.lower()
    category = PHOTO_TYPES.get(topic)
    if category is None:  # typed word: use a matching category if there is one
        word = topic.strip()
        for name in (word, word + "s", word.rstrip("s")):
            cat = f"Quality images of {name}"
            if _category_exists(cat):
                category = cat
                break
    titles = _category_titles(category, count, progress, label) if category else []
    if len(titles) < count and topic not in PHOTO_TYPES:
        try:
            titles += [t for t in _search_titles(topic, count - len(titles), progress, label)
                       if t not in titles]
        except RuntimeError:
            if not titles:
                raise
    return _thumb_urls(titles, progress, label)


def topic_folder(topic):
    slug = "".join(c if c.isalnum() else "_" for c in topic.lower()).strip("_") or "any"
    return os.path.join(RANDOM_DIR, "any" if topic == ANY_TOPIC else slug)


def download_photos(topic=ANY_TOPIC, count=RANDOM_COUNT, progress=None):
    """Download photos of a type (menu choice or any typed word) to use as tiles.
    Returns (folder, number downloaded)."""
    topic = (topic or ANY_TOPIC).strip()
    if topic == ANY_TOPIC:
        urls, label = _picsum_urls(count), "random"
    else:
        urls, label = _topic_urls(topic, count, progress), topic.lower()
    if not urls:
        raise RuntimeError(f"No photos found for \"{topic}\". Try another word.")

    folder = topic_folder(topic)
    if os.path.isdir(folder):
        shutil.rmtree(folder)
    os.makedirs(folder)
    _fetch_all(urls, folder, progress, label)
    got = len([f for f in os.listdir(folder) if f.endswith(".jpg")])
    if not got:
        raise RuntimeError("Could not download photos. Check your internet connection.")
    return folder, got


def tile_size_for(tiles_across, tiles_down, long_side):
    """Tile size that gives a sharp, print-ready mosaic of the chosen size."""
    px = long_side // max(tiles_across, tiles_down)
    return max(MIN_TILE_PX, min(MAX_TILE_PX, px))


def make_mosaic(main_path, tiles_across, tile_folder=None, tint_strength=0.6,
                long_side=QUALITY[DEFAULT_QUALITY], blend=0.25, progress=None):
    """Build the mosaic. Returns (image, number of tiles).

    tint_strength: how far each small photo is recoloured toward the original.
    blend: how much of the original photo is laid faintly over the result."""
    with Image.open(main_path) as src:
        src = ImageOps.exif_transpose(src).convert("RGB")

    w, h = src.size
    tiles_down = max(1, round(tiles_across * h / w))
    tile_px = tile_size_for(tiles_across, tiles_down, long_side)

    # The original's colour pattern for every tile position.
    grid_img = src.resize((tiles_across * GRID, tiles_down * GRID), Image.Resampling.BOX)
    cells = (np.asarray(grid_img, dtype=np.float32)
             .reshape(tiles_down, GRID, tiles_across, GRID, 3)
             .transpose(0, 2, 1, 3, 4)
             .reshape(tiles_down, tiles_across, -1))

    if tile_folder:
        images = load_tiles(tile_folder, tile_px, progress)
        if not images:
            raise ValueError("No readable photos found in the tile folder.")
    else:
        images = [ImageOps.fit(src, (tile_px, tile_px), Image.Resampling.LANCZOS)]
    tiles = TileSet(images)

    out = np.zeros((tiles_down * tile_px, tiles_across * tile_px, 3), dtype=np.uint8)
    used = np.full((tiles_down, tiles_across), -1, dtype=np.int64)  # photo index per cell
    shortlist = min(len(tiles), 24)
    total = tiles_across * tiles_down
    for y in range(tiles_down):
        dist = tiles.distances(cells[y])
        for x in range(tiles_across):
            # Photos used nearby are skipped so the same picture doesn't clump.
            near = set(used[y, max(0, x - 2):x].tolist())
            if y:
                near.update(used[max(0, y - 2):y, max(0, x - 2):x + 3].ravel().tolist())
            row = dist[x]
            best = np.argpartition(row, shortlist - 1)[:shortlist]
            best = best[np.argsort(row[best])]
            idx = next((int(i) for i in best if int(i) // 2 not in near), int(best[0]))
            used[y, x] = idx // 2

            tile = fit_tile(tiles.pixels(idx), tiles.sigs[idx], cells[y, x], tint_strength)
            out[y * tile_px:(y + 1) * tile_px, x * tile_px:(x + 1) * tile_px] = \
                np.clip(tile, 0, 255).astype(np.uint8)
        if progress:
            progress(f"Building mosaic… {(y + 1) * tiles_across * 100 // total}%")

    result = Image.fromarray(out)
    if blend > 0:
        if progress:
            progress("Blending in the original photo…")
        overlay = src.resize(result.size, Image.Resampling.LANCZOS)
        result = Image.blend(result, overlay, blend)
    return result, total


# ---------------------------------------------------------------- window app

class App(tk.Tk):
    NO_FOLDER_TEXT = "No folder: photos of the chosen type are downloaded when you click Create"

    def __init__(self):
        super().__init__()
        self.title("Photo Mosaic Maker")
        self.geometry("1040x820")
        self.minsize(700, 560)

        self.main_path = None
        self.tile_folder = None
        self.result = None
        self._preview_src = None
        self._preview_img = None
        self._queue = queue.Queue()

        self._build_ui()
        self.after(100, self._poll_queue)

    def _build_ui(self):
        pad = {"padx": 8, "pady": 4}
        controls = ttk.Frame(self, padding=10)
        controls.pack(fill="x")

        # Step 1: main photo
        ttk.Button(controls, text="1. Choose Photo…", command=self.pick_photo)\
            .grid(row=0, column=0, sticky="w", **pad)
        self.photo_lbl = ttk.Label(controls, text="No photo chosen", foreground="gray")
        self.photo_lbl.grid(row=0, column=1, columnspan=3, sticky="w", **pad)

        # Step 2: which small photos to use
        ttk.Label(controls, text="2. Small photos:").grid(row=1, column=0, sticky="w", **pad)
        src = ttk.Frame(controls)
        src.grid(row=1, column=1, columnspan=3, sticky="w", **pad)
        ttk.Label(src, text="Type").pack(side="left")
        self.topic_var = tk.StringVar(value=ANY_TOPIC)
        ttk.Combobox(src, textvariable=self.topic_var, values=list(PHOTO_TYPES),
                     width=24).pack(side="left", padx=(4, 12))
        ttk.Label(src, text="How many").pack(side="left")
        self.count_var = tk.IntVar(value=RANDOM_COUNT)
        ttk.Spinbox(src, from_=50, to=1000, increment=50, textvariable=self.count_var,
                    width=6).pack(side="left", padx=(4, 12))
        ttk.Label(src, text="(pick a type, or type any word: roses, horses, Paris…)",
                  foreground="gray").pack(side="left")

        ttk.Button(controls, text="   or use my own folder…", command=self.pick_folder)\
            .grid(row=2, column=0, sticky="w", **pad)
        self.folder_lbl = ttk.Label(controls, text=self.NO_FOLDER_TEXT, foreground="gray")
        self.folder_lbl.grid(row=2, column=1, columnspan=2, sticky="w", **pad)
        ttk.Button(controls, text="Clear", command=self.clear_folder)\
            .grid(row=2, column=3, sticky="w", **pad)

        # Step 3: number of tiles
        ttk.Label(controls, text="3. Tiles across:").grid(row=3, column=0, sticky="w", **pad)
        self.tiles_var = tk.IntVar(value=100)
        ttk.Scale(controls, from_=10, to=150, variable=self.tiles_var, length=260,
                  command=lambda _v: self._update_counts())\
            .grid(row=3, column=1, sticky="w", **pad)
        self.count_lbl = ttk.Label(controls, text="")
        self.count_lbl.grid(row=3, column=2, columnspan=2, sticky="w", **pad)

        # Tint strength
        ttk.Label(controls, text="Colour match:").grid(row=4, column=0, sticky="w", **pad)
        self.tint_var = tk.DoubleVar(value=0.6)
        ttk.Scale(controls, from_=0.0, to=1.0, variable=self.tint_var, length=260)\
            .grid(row=4, column=1, sticky="w", **pad)
        ttk.Label(controls, text="(more = small photos follow the original's colours)",
                  foreground="gray").grid(row=4, column=2, columnspan=2, sticky="w", **pad)

        # Original photo blend
        ttk.Label(controls, text="Original photo:").grid(row=5, column=0, sticky="w", **pad)
        self.blend_var = tk.DoubleVar(value=0.25)
        ttk.Scale(controls, from_=0.0, to=0.6, variable=self.blend_var, length=260)\
            .grid(row=5, column=1, sticky="w", **pad)
        ttk.Label(controls, text="(more = original clearer, small photos fainter)",
                  foreground="gray").grid(row=5, column=2, columnspan=2, sticky="w", **pad)

        # Output quality
        ttk.Label(controls, text="Quality:").grid(row=6, column=0, sticky="w", **pad)
        self.quality_var = tk.StringVar(value=DEFAULT_QUALITY)
        ttk.Combobox(controls, textvariable=self.quality_var, values=list(QUALITY),
                     state="readonly", width=22).grid(row=6, column=1, sticky="w", **pad)
        ttk.Label(controls, text="(higher = sharper when zoomed, bigger file)",
                  foreground="gray").grid(row=6, column=2, columnspan=2, sticky="w", **pad)

        # Step 4: actions
        actions = ttk.Frame(controls)
        actions.grid(row=7, column=0, columnspan=4, sticky="w", pady=(8, 0))
        self.create_btn = ttk.Button(actions, text="4. Create Mosaic", command=self.create)
        self.create_btn.pack(side="left", padx=8)
        self.save_btn = ttk.Button(actions, text="Save…", command=self.save, state="disabled")
        self.save_btn.pack(side="left", padx=8)
        self.status = ttk.Label(actions, text="Choose a photo to begin.")
        self.status.pack(side="left", padx=12)

        # Preview
        self.canvas = tk.Label(self, background="#222", text="Preview appears here",
                               foreground="#888")
        self.canvas.pack(fill="both", expand=True, padx=10, pady=10)
        self.canvas.bind("<Configure>", lambda _e: self._show_preview())

        self._update_counts()

    # -- helpers
    def _update_counts(self):
        n = int(self.tiles_var.get())
        if self.main_path:
            with Image.open(self.main_path) as im:
                w, h = ImageOps.exif_transpose(im).size
            down = max(1, round(n * h / w))
            self.count_lbl.config(text=f"{n} × {down} = {n * down:,} photos")
        else:
            self.count_lbl.config(text=f"{n} across")

    def _set_status(self, text):
        # Called from the worker thread: only hand the message over.
        self._queue.put(("status", text))

    def _poll_queue(self):
        # Runs on the main thread; applies worker messages to the window.
        try:
            while True:
                kind, payload = self._queue.get_nowait()
                if kind == "status":
                    self.status.config(text=payload)
                else:
                    self._done(*payload)
        except queue.Empty:
            pass
        self.after(100, self._poll_queue)

    def _set_preview_src(self, img):
        # Keep a reduced copy for the on-screen preview (the full mosaic is huge).
        small = img.copy()
        small.thumbnail((PREVIEW_PX, PREVIEW_PX), Image.Resampling.LANCZOS)
        self._preview_src = small

    def _show_preview(self):
        img = self._preview_src
        if img is None:
            return
        cw = max(self.canvas.winfo_width() - 10, 50)
        ch = max(self.canvas.winfo_height() - 10, 50)
        preview = img.copy()
        preview.thumbnail((cw, ch), Image.Resampling.LANCZOS)
        self._preview_img = ImageTk.PhotoImage(preview)
        self.canvas.config(image=self._preview_img, text="")

    # -- actions
    def pick_photo(self):
        path = filedialog.askopenfilename(
            title="Choose a photo",
            filetypes=[("Images", " ".join("*" + e for e in IMAGE_EXTS)), ("All files", "*")])
        if not path:
            return
        self.main_path = path
        self.result = None
        self.save_btn.config(state="disabled")
        self.photo_lbl.config(text=os.path.basename(path), foreground="")
        self.status.config(text="Ready. Click Create Mosaic.")
        with Image.open(path) as im:
            self._set_preview_src(ImageOps.exif_transpose(im).convert("RGB"))
        self._update_counts()
        self._show_preview()

    def pick_folder(self):
        folder = filedialog.askdirectory(title="Choose a folder of tile photos")
        if folder:
            self.tile_folder = folder
            self.folder_lbl.config(text=folder, foreground="")

    def clear_folder(self):
        self.tile_folder = None
        self.folder_lbl.config(text=self.NO_FOLDER_TEXT, foreground="gray")

    def create(self):
        if not self.main_path:
            messagebox.showinfo("Photo Mosaic Maker", "Please choose a photo first.")
            return
        topic = self.topic_var.get().strip() or ANY_TOPIC
        try:
            count = max(10, min(1000, int(self.count_var.get())))
        except (tk.TclError, ValueError):
            count = RANDOM_COUNT
        self.create_btn.config(state="disabled")
        self.save_btn.config(state="disabled")
        settings = (int(self.tiles_var.get()), float(self.tint_var.get()),
                    QUALITY[self.quality_var.get()], float(self.blend_var.get()))
        threading.Thread(target=self._work,
                         args=(self.main_path, self.tile_folder, topic, count, settings),
                         daemon=True).start()

    def _tiles_for(self, folder, topic, count):
        """Where the small photos come from. Photos are downloaded only now,
        when a mosaic is made, and reused next time for the same type."""
        if folder:                      # the user's own folder
            return folder
        if topic == NO_DOWNLOAD:        # the main photo itself
            return None
        cached = topic_folder(topic)
        if os.path.isdir(cached):
            have = len([f for f in os.listdir(cached) if f.lower().endswith(IMAGE_EXTS)])
            if have >= count * 0.9:     # already downloaded earlier: reuse
                return cached
        folder, _got = download_photos(topic, count, progress=self._set_status)
        return folder

    def _work(self, main_path, folder, topic, count, settings):
        tiles_across, tint, long_side, blend = settings
        try:
            tile_folder = self._tiles_for(folder, topic, count)
            img, total = make_mosaic(main_path, tiles_across, tile_folder, tint, long_side,
                                     blend, progress=self._set_status)
        except Exception as exc:
            self._queue.put(("done", (None, f"Error: {exc}")))
            return
        self._queue.put(("done", (img, f"Done! Made from {total:,} photos. "
                                       f"Size {img.width}×{img.height}px.")))

    def _done(self, img, text):
        self.create_btn.config(state="normal")
        self.status.config(text=text)
        if img is not None:
            self.result = img
            self._set_preview_src(img)
            self.save_btn.config(state="normal")
            self._show_preview()

    def save(self):
        if self.result is None:
            return
        base = os.path.splitext(os.path.basename(self.main_path))[0]
        path = filedialog.asksaveasfilename(
            title="Save mosaic", initialfile=f"{base}_mosaic.jpg", defaultextension=".jpg",
            filetypes=[("JPEG", "*.jpg"), ("PNG", "*.png")])
        if path:
            self.status.config(text="Saving…")
            self.update_idletasks()
            self.result.save(path, quality=95, subsampling=0)
            self.status.config(text=f"Saved to {path}")
            if sys.platform == "darwin":
                subprocess.Popen(["open", path])  # show full-size result in Preview


if __name__ == "__main__":
    App().mainloop()
