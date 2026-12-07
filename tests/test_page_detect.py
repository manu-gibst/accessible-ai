from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from accessible_ai.page_detect import detect_page
from accessible_ai.page_geometry import order_corners
from page_synth import a4_quad, render_scene


class DetectionTests(unittest.TestCase):
    def assert_corners(self, quad, scene, tolerance=0.03):
        detection = detect_page(scene)
        self.assertIsNotNone(detection)
        width, height = detection.size
        found = detection.corners / [width, height]
        error = np.abs(found - order_corners(quad)).max()
        self.assertLess(error, tolerance, f"corners {np.round(found, 2).tolist()}")

    def test_full_page_on_plain_background(self):
        quad = a4_quad((0.5, 0.45))
        self.assert_corners(quad, render_scene(quad))

    def test_lamp_next_to_the_page_is_not_part_of_it(self):
        quad = a4_quad((0.5, 0.45))
        self.assert_corners(quad, render_scene(quad, background="lamp"))

    def test_dim_vignetted_page(self):
        quad = a4_quad((0.5, 0.45))
        self.assert_corners(quad, render_scene(quad, vignette=True))

    def test_tilted_page(self):
        quad = a4_quad((0.5, 0.45), angle=12)
        self.assert_corners(quad, render_scene(quad))

    def test_upside_down_page_gives_the_same_corners(self):
        quad = a4_quad((0.5, 0.45))
        self.assert_corners(quad, render_scene(quad, rotate=2))

    def test_landscape_page(self):
        quad = a4_quad((0.5, 0.45), width=0.9, landscape=True)
        self.assert_corners(quad, render_scene(quad, rotate=1))

    def test_one_corner_outside_the_frame_is_inferred(self):
        quad = a4_quad((0.66, 0.60), angle=8)
        self.assert_corners(quad, render_scene(quad), tolerance=0.10)

    def test_two_corners_visible_infers_the_bottom_pair(self):
        quad = a4_quad((0.5, 0.78))
        self.assert_corners(quad, render_scene(quad, lines=38))

    def test_one_visible_corner_is_not_enough(self):
        self.assertIsNone(detect_page(render_scene(a4_quad((1.0, 1.05)))))

    def test_clutter_without_a_page_finds_nothing(self):
        nowhere = [(-5, -5), (-4, -5), (-4, -4), (-5, -4)]
        for background in ("clutter", "screen"):
            self.assertIsNone(detect_page(render_scene(nowhere, background=background)))


if __name__ == "__main__":
    unittest.main()
