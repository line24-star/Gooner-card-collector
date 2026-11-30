"""Cached WebP thumbnails. Written only under data_dir, never inside the media folder."""

import logging
import os
import re
import time
import uuid
from pathlib import Path

from PIL import Image, ImageOps

from ..config import settings

log = logging.getLogger("mco.thumbs")

THUMB_MAX = 720  # full-art cards fill the whole face; ~720 px keeps md/lg sharp at 2x DPR
THUMB_QUALITY = 80


def thumb_path(sha256: str) -> Path:
    # The size is in the name, so changing THUMB_MAX regenerates thumbnails lazily on next request.
    return settings.data_dir / "thumbs" / sha256[:2] / f"{sha256}-{THUMB_MAX}.webp"


def ensure_thumb(src: Path, sha256: str) -> Path | None:
    dest = thumb_path(sha256)
    if dest.exists():
        return dest
    tmp = dest.with_name(f"{dest.name}.{uuid.uuid4().hex}.tmp")
    try:
        with Image.open(src) as im:
            im.seek(0)  # first frame for animated formats
            im = ImageOps.exif_transpose(im)
            im = im.convert("RGB")
            im.thumbnail((THUMB_MAX, THUMB_MAX))
            dest.parent.mkdir(parents=True, exist_ok=True)
            im.save(tmp, "WEBP", quality=THUMB_QUALITY)
        os.replace(tmp, dest)
    except Exception:  # contract: never raise for a bad source; Pillow can raise many types
        log.warning("thumbnail failed for %s", src, exc_info=True)
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return None
    return dest


_THUMB_NAME = re.compile(r"^([0-9a-f]{64})-(\d+)\.webp$")
TMP_MAX_AGE = 3600  # a half-written thumbnail older than this belongs to a write that died


def sweep(known_sha256: set[str], now: float | None = None) -> dict:
    """Delete thumbnails that can never be shown again (v0.10.0). Returns `{deleted, bytes}`.

    `known_sha256`: the hash of every card on record, MISSING ONES INCLUDED. A card whose file is
    gone is only hidden: it comes back when the file does, or when the media folder is switched
    back, and its thumbnail with it. So "gone for good" is not decided from the files at all. What
    is deleted is only what no card on record can ever ask for:

    * a thumbnail whose hash belongs to no card at all (cards are never deleted, so these come
      from another database that used this data folder, or from a restored older one)
    * a thumbnail in another size than today's (`THUMB_MAX`): the size is part of the name, so it
      is never read again; the card gets a new one the next time it is shown
    * a temporary file of a write that never finished, older than an hour

    Anything else in the folder (a file with a name this module does not write) is left alone.
    Never raises for a file that cannot be removed."""
    root = settings.data_dir / "thumbs"
    out = {"deleted": 0, "bytes": 0}
    if not root.is_dir():
        return out
    now = time.time() if now is None else now
    for folder in root.iterdir():
        if not folder.is_dir():
            continue
        for f in folder.iterdir():
            try:
                if not f.is_file():
                    continue
                m = _THUMB_NAME.match(f.name)
                if m is not None:
                    stale = m.group(1) not in known_sha256 or int(m.group(2)) != THUMB_MAX
                elif f.name.endswith(".tmp") and _THUMB_NAME.match(f.name.split(".webp.", 1)[0] + ".webp"):
                    stale = now - f.stat().st_mtime > TMP_MAX_AGE
                else:
                    continue
                if stale:
                    size = f.stat().st_size
                    f.unlink()
                    out["deleted"] += 1
                    out["bytes"] += size
            except OSError:
                log.warning("could not remove old thumbnail %s", f, exc_info=True)
        try:
            next(folder.iterdir())
        except StopIteration:
            try:
                folder.rmdir()  # an emptied folder goes too
            except OSError:
                pass
        except OSError:
            pass
    if out["deleted"]:
        log.info("Removed %d old thumbnails (%d bytes)", out["deleted"], out["bytes"])
    return out
