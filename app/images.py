import io
import os
import uuid

from flask import current_app
from PIL import Image, ImageOps, UnidentifiedImageError

SIZE = 600                    # finished pictures are 600 x 600 pixels
MAX_PIXELS = 40_000_000       # refuse absurdly large pictures (a 12-megapixel phone photo is far below this)
WEB_PREFIX = "/static/uploads/items/"


class ImageError(Exception):
    """The picture can't be used. The message is safe to show to the person."""


def _folder():
    return os.path.join(current_app.static_folder, "uploads", "items")


def _process_and_save(stream):
    """Turn a picture into a small square JPEG and return its web path."""
    try:
        img = Image.open(stream)                          # this checks the file is really a picture
        if img.width * img.height > MAX_PIXELS:
            raise ImageError("That picture is too large. Please choose a smaller photo.")

        img = ImageOps.exif_transpose(img)                # phones save portrait photos "sideways" plus a rotate flag: apply it
        if img.mode in ("RGBA", "LA", "P"):               # transparent PNGs: put them on white, not black
            img = img.convert("RGBA")
            flat = Image.new("RGB", img.size, "white")
            flat.paste(img, mask=img.getchannel("A"))
            img = flat
        else:
            img = img.convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise ImageError("That file doesn't look like a picture. Try a JPG or PNG photo.")

    img = ImageOps.fit(img, (SIZE, SIZE), Image.Resampling.LANCZOS)   # crop to a centered square, then shrink

    os.makedirs(_folder(), exist_ok=True)
    name = uuid.uuid4().hex + ".jpg"                      # our own random name: the uploaded file's name is never used
    img.save(os.path.join(_folder(), name), "JPEG", quality=82, optimize=True)
    return WEB_PREFIX + name


def save_item_photo(file_storage):
    """An uploaded photo (from the phone's camera or gallery)."""
    return _process_and_save(file_storage.stream)


def save_item_photo_from_bytes(data):
    """A picture we downloaded ourselves: BytesIO makes raw bytes behave like a file."""
    return _process_and_save(io.BytesIO(data))


def delete_item_photo(path):
    """Delete a photo we saved ourselves. Anything else (like an old web link) is left alone."""
    if not path or not path.startswith(WEB_PREFIX):
        return
    full = os.path.join(_folder(), os.path.basename(path))   # basename: a path can't wander out of the folder
    if os.path.isfile(full):
        os.remove(full)