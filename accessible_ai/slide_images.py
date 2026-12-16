"""Slide pictures for answers, rendered from the uploaded PDF (the PDF itself is not kept)."""

from io import BytesIO

import pypdfium2

SLIDE_SIDE = 1280
SLIDE_QUALITY = 80


def iter_slides(source, numbers):
    """(page number, JPEG) one at a time; `source` is PDF bytes or a path to the PDF."""
    document = pypdfium2.PdfDocument(source)
    try:
        pages = sorted(set(numbers))
        for number in pages:
            if number < 1 or number > len(document):
                raise ValueError(f"Page {number} is not in this PDF.")
        for number in pages:
            page = document[number - 1]
            width, height = page.get_size()
            image = page.render(scale=SLIDE_SIDE / max(width, height, 1)).to_pil().convert("RGB")
            image.thumbnail((SLIDE_SIDE, SLIDE_SIDE))
            output = BytesIO()
            image.save(output, format="JPEG", quality=SLIDE_QUALITY)
            yield number, output.getvalue()
    finally:
        document.close()


def render_slides(source, numbers):
    return dict(iter_slides(source, numbers))
