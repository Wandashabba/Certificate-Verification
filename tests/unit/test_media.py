import io

from PIL import Image

from certver.verify.media import MAX_IMAGE_EDGE, Media, Unsupported, normalize


def _png(size=(800, 600)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, "white").save(buf, format="PNG")
    return buf.getvalue()


def test_small_png_passes_through_unchanged():
    data = _png()
    media = normalize("image/png", data)
    assert media == Media(kind="image", media_type="image/png", data=data)


def test_large_image_is_downscaled_to_jpeg():
    media = normalize("image/png", _png((5000, 3000)))
    assert isinstance(media, Media) and media.media_type == "image/jpeg"
    assert max(Image.open(io.BytesIO(media.data)).size) == MAX_IMAGE_EDGE


def test_other_image_types_are_converted():
    buf = io.BytesIO()
    Image.new("RGB", (100, 100)).save(buf, format="BMP")
    media = normalize("image/bmp", buf.getvalue())
    assert isinstance(media, Media) and media.media_type == "image/jpeg"


def test_heic_is_converted():
    from pillow_heif import from_pillow

    buf = io.BytesIO()
    from_pillow(Image.new("RGB", (64, 64), "white")).save(buf, format="HEIF")
    media = normalize("image/heic", buf.getvalue())
    assert isinstance(media, Media) and media.media_type == "image/jpeg"


def test_pdf_is_a_document():
    media = normalize("application/pdf", b"%PDF-1.4 ...")
    assert isinstance(media, Media) and media.kind == "document"


def test_broken_image_and_unknown_types_are_unsupported():
    assert isinstance(normalize("image/png", b"not an image"), Unsupported)
    result = normalize("application/zip", b"PK")
    assert isinstance(result, Unsupported) and "application/zip" in result.reason


def test_hash_is_stable():
    assert normalize("application/pdf", b"x").sha256 == normalize("application/pdf", b"x").sha256
