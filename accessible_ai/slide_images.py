"""Slide pictures for answers, rendered from the uploaded PDF (the PDF itself is not kept)."""

from io import BytesIO

import pypdfium2

SLIDE_SIDE = 1280
SLIDE_QUALITY = 80


def render_slides(raw, numbers):
    document = pypdfium2.PdfDocument(raw)
    try:
        pictures = {}
        for number in sorted(set(numbers)):
            page = document[number - 1]
            width, height = page.get_size()
            image = page.render(scale=SLIDE_SIDE / max(width, height, 1)).to_pil().convert("RGB")
            image.thumbnail((SLIDE_SIDE, SLIDE_SIDE))
            output = BytesIO()
            image.save(output, format="JPEG", quality=SLIDE_QUALITY)
            pictures[number] = output.getvalue()
        return pictures
    finally:
        document.close()
