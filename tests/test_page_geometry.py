import unittest

import numpy as np

from accessible_ai.page_geometry import (convex_intersection_area, flat_dimensions,
                                         interior_angle, intersect, line_through,
                                         order_corners, rect_poly)


class GeometryTests(unittest.TestCase):
    def test_order_is_clockwise_from_the_corner_nearest_the_frame_top_left(self):
        shuffled = [(0.9, 0.9), (0.1, 0.1), (0.9, 0.1), (0.1, 0.9)]
        np.testing.assert_allclose(order_corners(shuffled),
                                   [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]])
        np.testing.assert_allclose(order_corners(shuffled[::-1]),
                                   [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]])

    def test_order_handles_corners_outside_the_frame(self):
        ordered = order_corners([(1.4, -0.2), (1.2, 1.3), (-0.3, 1.1), (-0.1, 0.0)])
        np.testing.assert_allclose(ordered[0], (-0.1, 0.0))
        np.testing.assert_allclose(ordered[1], (1.4, -0.2))

    def test_lines_intersect_and_parallel_lines_do_not(self):
        horizontal = line_through((0, 0), (1, 0))
        vertical = line_through((2, -1), (2, 5))
        np.testing.assert_allclose(intersect(horizontal, vertical), (2, 0), atol=1e-9)
        self.assertIsNone(intersect(horizontal, line_through((0, 3), (5, 3))))

    def test_interior_angle_of_a_right_corner(self):
        self.assertAlmostEqual(interior_angle((1, 0), (0, 0), (0, 1)), 90.0)

    def test_flat_dimensions_follow_the_longer_pair_of_edges(self):
        portrait = [(0, 0), (210, 0), (210, 297), (0, 297)]
        landscape = [(0, 0), (297, 0), (297, 210), (0, 210)]
        self.assertEqual(flat_dimensions(portrait), (210.0, 297.0))
        self.assertEqual(flat_dimensions(landscape), (297.0, 210.0))

    def test_convex_intersection_area(self):
        self.assertAlmostEqual(
            convex_intersection_area(rect_poly(0, 0, 10, 10), rect_poly(5, 5, 15, 15)), 25.0)
        self.assertAlmostEqual(
            convex_intersection_area(rect_poly(0, 0, 10, 10), rect_poly(20, 20, 30, 30)), 0.0)


if __name__ == "__main__":
    unittest.main()
