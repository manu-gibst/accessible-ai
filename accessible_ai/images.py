import warnings
from dataclasses import dataclass
from io import BytesIO

from PIL import Image, UnidentifiedImageError


MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 25_000_000


def normalize_image(data):
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("Image exceeds 10 MB. Choose a smaller photo.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data)) as source:
                if source.width * source.height > MAX_PIXELS:
                    raise ValueError("Image exceeds 25 megapixels. Choose a smaller photo.")
                from PIL import ImageOps
                image = ImageOps.exif_transpose(source).convert("RGB")
                image.thumbnail((2048, 2048))
                output = BytesIO()
                image.save(output, format="PNG")
                return output.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        raise ValueError("Unsupported or damaged image. Use JPEG, PNG, or WebP.") from error


def preview_jpeg(normalized_image):
    """Make a small, metadata-free preview from an already normalized image."""
    with Image.open(BytesIO(normalized_image)) as image:
        image.thumbnail((2048, 2048))
        output = BytesIO()
        image.save(output, format="JPEG", quality=82)
        return output.getvalue()


@dataclass
class StagedPhoto:
    capture_id: int
    image: bytes
    thumbnail: bytes
    owner: object
    page: dict | None = None

