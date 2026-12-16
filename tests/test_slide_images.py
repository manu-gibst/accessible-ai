# tests/test_slide_images.py
from io import BytesIO
import unittest

from PIL import Image

from accessible_ai.slide_images import render_slides


def three_page_pdf():
    pages = [Image.new("RGB", (1600, 900), color) for color in ("white", "navy", "red")]
    out = BytesIO()
    pages[0].save(out, format="PDF", save_all=True, append_images=pages[1:])
    return out.getvalue()


class RenderTests(unittest.TestCase):
    def test_renders_only_the_requested_pages_as_jpeg(self):
        pictures = render_slides(three_page_pdf(), [1, 3])
        self.assertEqual(sorted(pictures), [1, 3])
        with Image.open(BytesIO(pictures[3])) as picture:
            self.assertEqual(picture.format, "JPEG")
            self.assertEqual(max(picture.size), 1280)
            red, green, blue = picture.convert("RGB").getpixel((10, 10))
            self.assertTrue(red > 200 and green < 60 and blue < 60, (red, green, blue))  # the red page
        with Image.open(BytesIO(pictures[1])) as picture:
            white = picture.convert("RGB").getpixel((10, 10))
            self.assertTrue(all(channel > 200 for channel in white), white)  # the white page
        self.assertNotEqual(pictures[1], pictures[3])

    def test_rejects_page_numbers_outside_the_pdf(self):
        raw = three_page_pdf()
        with self.assertRaisesRegex(ValueError, "Page 0 is not in this PDF."):
            render_slides(raw, [0])
        with self.assertRaisesRegex(ValueError, "Page 4 is not in this PDF."):
            render_slides(raw, [4])


if __name__ == "__main__":
    unittest.main()
