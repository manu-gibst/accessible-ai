import dataclasses
import importlib
import importlib.util
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from accessible_ai import page_check
from accessible_ai.page_check import NOT_FOUND, check_page, check_page_png
from page_synth import a4_quad, render_scene


class VerdictTests(unittest.TestCase):
    def test_full_page_passes_with_all_corners_visible(self):
        result = check_page(render_scene(a4_quad((0.5, 0.45))))
        self.assertTrue(result.ok)
        self.assertEqual(result.visible, (True, True, True, True))
        self.assertFalse(result.inferred)
        self.assertGreaterEqual(result.content_fraction, 0.99)
        self.assertFalse(result.cut_text)

    def test_lamp_vignette_and_rotated_pages_pass(self):
        quad = a4_quad((0.5, 0.45))
        for options in ({"background": "lamp"}, {"vignette": True}, {"rotate": 1}, {"rotate": 2}):
            with self.subTest(options):
                self.assertTrue(check_page(render_scene(quad, **options)).ok)

    def test_corners_are_clockwise_from_the_corner_nearest_top_left(self):
        corners = check_page(render_scene(a4_quad((0.5, 0.45)))).corners
        (x0, y0), (x1, y1), (x2, y2), (x3, y3) = corners
        self.assertLess(x0, x1)
        self.assertLess(y1, y2)
        self.assertLess(x3, x2)
        self.assertLess(y0, y3)

    def test_text_running_off_the_bottom_fails_even_with_two_corners_visible(self):
        result = check_page(render_scene(a4_quad((0.5, 0.78)), lines=38))
        self.assertFalse(result.ok)
        self.assertEqual(result.visible, (True, True, False, False))
        self.assertTrue(result.cut_text)

    def test_text_that_ends_inside_the_frame_passes_with_the_page_running_off(self):
        result = check_page(render_scene(a4_quad((0.5, 0.78)), lines=12))
        self.assertTrue(result.ok)
        self.assertFalse(result.cut_text)
        # The bottom pair is out of view (guessed from the A4 shape), not visible mid-page.
        self.assertEqual(result.visible, (True, True, False, False))
        self.assertTrue(result.inferred)
        self.assertGreater(min(y for _, y in result.corners[2:]), 1.0)

    def test_text_cut_at_the_side_fails(self):
        # The right end of every long line is outside the frame.
        result = check_page(render_scene(a4_quad((0.80, 0.45))))
        self.assertFalse(result.ok)
        self.assertEqual(result.visible, (True, False, False, True))
        self.assertLess(result.content_fraction, 0.90)

    def test_line_starts_cut_at_the_left_fail(self):
        # Every line starts at the left margin, so a left cut chops a column of lines.
        result = check_page(render_scene(a4_quad((0.22, 0.45))))
        self.assertFalse(result.ok)
        self.assertTrue(result.cut_text)

    def test_blank_margin_off_the_side_passes(self):
        # Only the blank right margin and one corner are out of view; all text is seen.
        # Regression: the dark wedge where the page edge leaves the frame counted as cut text.
        result = check_page(render_scene(a4_quad((0.66, 0.60), angle=8)))
        self.assertTrue(result.ok)
        self.assertEqual(result.visible, (True, False, True, True))
        self.assertFalse(result.cut_text)

    def test_perspective_page_with_both_bottom_corners_out_of_view_passes(self):
        quad = [(0.22, 0.30), (0.86, 0.32), (1.25, 0.95), (-0.25, 0.92)]
        result = check_page(render_scene(quad, lines=20))
        self.assertTrue(result.ok)
        self.assertEqual(result.visible, (True, True, False, False))

    def test_one_visible_corner_fails_without_corners(self):
        result = check_page(render_scene(a4_quad((1.0, 1.05))))
        self.assertFalse(result.ok)
        self.assertIsNone(result.corners)

    def test_no_page_fails(self):
        nowhere = [(-5, -5), (-4, -5), (-4, -4), (-5, -4)]
        self.assertEqual(check_page(render_scene(nowhere, background="clutter")), NOT_FOUND)

    def test_png_bytes_give_the_same_verdict(self):
        scene = render_scene(a4_quad((0.5, 0.45)))
        encoded = cv2.imencode(".png", scene)[1].tobytes()
        self.assertTrue(check_page_png(encoded).ok)
        self.assertEqual(check_page_png(b"not an image"), NOT_FOUND)

    def test_small_png_is_not_decoded_below_the_working_width(self):
        scene = render_scene(a4_quad((0.5, 0.45)), size=(800, 600))
        encoded = cv2.imencode(".png", scene)[1].tobytes()
        self.assertEqual(page_check.image_width(encoded), 800)
        with mock.patch.object(page_check, "check_page", wraps=page_check.check_page) as spy:
            check_page_png(encoded)
        self.assertGreaterEqual(spy.call_args.args[0].shape[1], 576)
        large = cv2.imencode(".jpg", render_scene(a4_quad((0.5, 0.45)), size=(1152, 2048)))[1].tobytes()
        self.assertEqual(page_check.image_width(large), 1152)
        self.assertEqual(page_check.decode_flag(1152), cv2.IMREAD_REDUCED_COLOR_2)
        self.assertEqual(page_check.decode_flag(None), cv2.IMREAD_COLOR)

    def test_import_without_opencv_disables_the_check(self):
        # Import a fresh copy of the module with `import cv2` failing. A copy, not a reload
        # in place: reloading would swap the PageCheck class under the other tests.
        spec = importlib.util.spec_from_file_location(
            "accessible_ai._page_check_without_cv2", page_check.__file__)
        copy = importlib.util.module_from_spec(spec)
        with mock.patch.dict(sys.modules, {"cv2": None}):  # None makes the import fail
            spec.loader.exec_module(copy)
        self.assertFalse(copy.AVAILABLE)
        self.assertEqual(copy.check_page_png(b"anything"), copy.NOT_FOUND)
        self.assertIs(sys.modules["cv2"], cv2)
        self.assertTrue(page_check.AVAILABLE)

    def test_missing_opencv_disables_the_check_instead_of_crashing(self):
        with mock.patch.object(page_check, "AVAILABLE", False):
            self.assertEqual(check_page(render_scene(a4_quad((0.5, 0.45)))), NOT_FOUND)
            self.assertEqual(check_page_png(b"anything"), NOT_FOUND)

    def test_result_is_json_serializable(self):
        result = check_page(render_scene(a4_quad((0.5, 0.45))))
        decoded = json.loads(json.dumps(dataclasses.asdict(result)))
        self.assertEqual(decoded["ok"], True)
        self.assertEqual(len(decoded["corners"]), 4)


class LiveOutlineTests(unittest.TestCase):
    """The live camera indicator: an outline only when all four corners were measured."""

    @staticmethod
    def jpeg(scene):
        return cv2.imencode(".jpg", scene, [cv2.IMWRITE_JPEG_QUALITY, 70])[1].tobytes()

    def test_full_page_in_a_stream_sized_frame_gets_four_corners(self):
        for size in ((640, 480), (320, 240)):
            with self.subTest(size=size):
                quad = a4_quad((0.5, 0.5), width=0.42, size=size, landscape=False)
                scene = render_scene(quad, size=size, lines=26)
                outline = page_check.live_outline(self.jpeg(scene))
                self.assertIsNotNone(outline)
                self.assertEqual(len(outline), 4)
                for (x, y), (ex, ey) in zip(outline, quad):
                    self.assertAlmostEqual(x, ex, delta=0.05)
                    self.assertAlmostEqual(y, ey, delta=0.05)

    def test_page_running_off_the_frame_gets_no_outline(self):
        scene = render_scene(a4_quad((0.5, 0.78)), size=(640, 480), lines=12)
        self.assertIsNone(page_check.live_outline(self.jpeg(scene)))

    def test_clutter_and_blank_frames_get_no_outline(self):
        clutter = render_scene([(-5, -5), (-4, -5), (-4, -4), (-5, -4)], size=(640, 480),
                               background="clutter")
        self.assertIsNone(page_check.live_outline(self.jpeg(clutter)))
        blank = np.full((480, 640, 3), 90, np.uint8)
        self.assertIsNone(page_check.live_outline(self.jpeg(blank)))

    def test_a_guessed_or_cut_corner_is_never_an_outline(self):
        cut = check_page(render_scene(a4_quad((0.5, 0.78))))
        self.assertIsNone(page_check.page_outline(cut))
        self.assertIsNone(page_check.page_outline(NOT_FOUND))

    def test_bad_bytes_and_missing_opencv_give_no_outline(self):
        self.assertIsNone(page_check.live_outline(b"not a jpeg"))
        with mock.patch.object(page_check, "AVAILABLE", False):
            self.assertIsNone(page_check.live_outline(b"anything"))


if __name__ == "__main__":
    unittest.main()
