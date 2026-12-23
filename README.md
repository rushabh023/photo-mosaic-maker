# Photo Mosaic Maker

Turn any photo into a **photo mosaic**: your picture rebuilt out of hundreds or
thousands of small photos. From a distance you see your photo; up close, every
tile is a different, sharp picture.

| Original | Mosaic | Zoomed in |
|---|---|---|
| ![original](docs/portrait_original.jpg) | ![mosaic](docs/portrait_result.jpg) | ![zoom](docs/portrait_zoomed_in.jpg) |
| ![original](docs/canoe_original.jpg) | ![mosaic](docs/canoe_result.jpg) | |

![app window](docs/app_window.jpg)

## Features

- Simple desktop window: choose a photo, click **Create Mosaic**, then **Save**.
- **Pick the type of small photos**: Flowers, Birds, Cats, Dogs, Beach, Mountains,
  City, Food, Cars and more, or type any word (roses, horses, Paris…).
  Photos are downloaded only when you make a mosaic, and reused next time.
- Or use **your own folder** of photos (family, wedding, travel…), or the
  photo itself as every tile.
- **HD output**: Normal 6,000 px, HD 10,000 px, Ultra HD 14,000 px, sharp
  enough to zoom in or print.
- Smart matching: each tile is matched on a 3×3 colour pattern so faces and
  edges line up, plus an adjustable faint overlay of the original.
- Reads JPG, PNG, WEBP, TIFF and iPhone **HEIC** photos.

## Install and run

You need **Python 3.9 or newer** (from <https://www.python.org>).

**macOS / Linux:** download this project, then double-click `run.command`
(or run `./run.command` in a terminal).

**Windows:** download this project, then double-click `run.bat`.

The first start sets everything up automatically, which takes about a minute.

Manual setup, if you prefer:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt      # Windows: .venv\Scripts\pip ...
.venv/bin/python mosaic.py                      # Windows: .venv\Scripts\python mosaic.py
```

> **Tkinter:** the window uses Python's built-in Tkinter. The python.org
> installers include it. On Homebrew Python run `brew install python-tk`; on
> Debian/Ubuntu run `sudo apt install python3-tk`.

## How to use

1. **Choose Photo…**: the picture to rebuild.
2. **Small photos**: pick a **Type** and **How many** (default 300), or click
   **use my own folder**.
3. Adjust if you like:
   - **Tiles across**: more tiles = more detail in the big picture.
   - **Colour match**: how much each small photo is recoloured to follow the original.
   - **Original photo**: faint overlay of the original. More = clearer original.
   - **Quality**: output size.
4. **Create Mosaic**, then **Save…**.

Tip: for the clearest result use 100–150 tiles across and HD or Ultra HD.

## Where the photos come from

- **Any (random)**: [Lorem Picsum](https://picsum.photos) (free photos from Unsplash).
- **Other types**: [Wikimedia Commons](https://commons.wikimedia.org)
  "Quality images" (freely licensed photographs; each has its own licence, see
  the photo's page on Commons).

Downloads are kept in `random_photos/<type>/`. Large downloads can take a few
minutes because these free services limit how fast photos can be fetched.
