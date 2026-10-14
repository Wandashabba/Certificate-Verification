"""Turn a downloaded file into something the model accepts (image or PDF), or explain why not."""

import hashlib
import io
from typing import Literal

from PIL import Image, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener
from pydantic import BaseModel, ConfigDict

register_heif_opener()

PASS_THROUGH_IMAGES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
MAX_IMAGE_EDGE = 2400  # px; large enough for certificate text, within API limits
MAX_IMAGE_BYTES = 3_750_000  # base64 adds a third, staying under the 5 MB image limit
MAX_PDF_BYTES = 20 * 1024 * 1024  # base64 must fit in the 32 MB request limit


class Media(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal["image", "document"]
    media_type: str
    data: bytes

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()


class Unsupported(BaseModel):
    model_config = ConfigDict(frozen=True)

    reason: str


def normalize(mime_type: str, data: bytes) -> Media | Unsupported:
    if mime_type == "application/pdf":
        if len(data) > MAX_PDF_BYTES:
            return Unsupported(reason="PDF is too large to check automatically")
        return Media(kind="document", media_type=mime_type, data=data)
    if mime_type.startswith("image/"):
        return _normalize_image(mime_type, data)
    return Unsupported(reason=f"Unsupported file type ({mime_type})")


def _normalize_image(mime_type: str, data: bytes) -> Media | Unsupported:
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError):
        return Unsupported(reason="Image could not be opened")

    if (
        mime_type in PASS_THROUGH_IMAGES
        and max(img.size) <= MAX_IMAGE_EDGE
        and len(data) <= MAX_IMAGE_BYTES
    ):
        return Media(kind="image", media_type=mime_type, data=data)

    img = ImageOps.exif_transpose(img).convert("RGB")
    img.thumbnail((MAX_IMAGE_EDGE, MAX_IMAGE_EDGE))
    for quality in (90, 80, 70):
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=quality)
        if out.tell() <= MAX_IMAGE_BYTES:
            return Media(kind="image", media_type="image/jpeg", data=out.getvalue())
    return Unsupported(reason="Image is too large to check automatically")
