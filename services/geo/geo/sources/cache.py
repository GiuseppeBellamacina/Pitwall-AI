"""Atomic writes of the on-disk cache: a container stopped mid-write never leaves a corrupt file that later builds trust."""

import io
from pathlib import Path


def write_atomic(path: Path, data: bytes | str):
    """tmp + rename, so a container stopped mid-write never leaves a corrupt cache file that later builds trust."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data) if isinstance(data, bytes) else tmp.write_text(data)
    tmp.replace(path)


def save_jpeg(img, path: Path, quality: int):
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    write_atomic(path, buf.getvalue())
