# tests/test_slide_images.py
from io import BytesIO
import unittest

from PIL import Image

from accessible_ai.slide_images import render_slides


class RenderTests(unittest.TestCase):
    def test_renders_only_the_requested_pages_as_jpeg(self):
        pages = [Image.new("RGB", (1600, 900), color) for color in ("white", "navy", "red")]
        out = BytesIO()
        pages[0].save(out, format="PDF", save_all=True, append_images=pages[1:])
        pictures = render_slides(out.getvalue(), [1, 3])
        self.assertEqual(sorted(pictures), [1, 3])
        with Image.open(BytesIO(pictures[3])) as picture:
            self.assertEqual(picture.format, "JPEG")
            self.assertEqual(max(picture.size), 1280)
            self.assertGreater(picture.getpixel((10, 10))[0], 200)  # the red page


if __name__ == "__main__":
    unittest.main()
