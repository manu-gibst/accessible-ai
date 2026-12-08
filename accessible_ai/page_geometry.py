"""Pure geometry for the page check. Needs numpy and OpenCV."""
import cv2
import numpy as np

A4_SHORT_MM, A4_LONG_MM = 210.0, 297.0
PX_PER_MM = 2


def order_corners(points):
    """Clockwise (on screen), starting at the corner nearest the frame's top-left.

    `points` are (x, y) in any consistent unit where the frame's top-left is (0, 0).
    """
    pts = np.asarray(points, dtype=float).reshape(-1, 2)
    center = pts.mean(axis=0)
    angles = np.arctan2(pts[:, 1] - center[1], pts[:, 0] - center[0])
    pts = pts[np.argsort(angles)]  # y points down, so increasing angle is clockwise
    start = int(np.argmin(np.hypot(pts[:, 0], pts[:, 1])))
    return np.roll(pts, -start, axis=0)


def interior_angle(prev_pt, pt, next_pt):
    a = np.asarray(prev_pt, float) - pt
    b = np.asarray(next_pt, float) - pt
    denom = np.linalg.norm(a) * np.linalg.norm(b)
    if denom < 1e-9:
        return 0.0
    return float(np.degrees(np.arccos(np.clip(np.dot(a, b) / denom, -1, 1))))


def line_through(p, q):
    p, q = np.asarray(p, float), np.asarray(q, float)
    a, b = q[1] - p[1], p[0] - q[0]
    norm = np.hypot(a, b)
    if norm < 1e-9:
        return None
    a, b = a / norm, b / norm
    return a, b, -(a * p[0] + b * p[1])


def intersect(l1, l2):
    """Intersection of two (a, b, c) lines, or None if they are almost parallel."""
    if l1 is None or l2 is None:
        return None
    d = l1[0] * l2[1] - l2[0] * l1[1]
    if abs(d) < 1e-3:
        return None
    return np.array([(l1[1] * l2[2] - l2[1] * l1[2]) / d,
                     (l2[0] * l1[2] - l1[0] * l2[2]) / d])


def flat_dimensions(corners):
    """(width_mm, height_mm) of the flat A4 page for ordered `corners`."""
    c = np.asarray(corners, float)
    top, right = np.linalg.norm(c[1] - c[0]), np.linalg.norm(c[2] - c[1])
    bottom, left = np.linalg.norm(c[2] - c[3]), np.linalg.norm(c[3] - c[0])
    if (top + bottom) / 2 >= (right + left) / 2:
        return A4_LONG_MM, A4_SHORT_MM
    return A4_SHORT_MM, A4_LONG_MM


def rect_poly(x0, y0, x1, y1):
    return np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], np.float32)


def convex_intersection_area(poly_a, poly_b):
    a = np.ascontiguousarray(poly_a, np.float32).reshape(-1, 1, 2)
    b = np.ascontiguousarray(poly_b, np.float32).reshape(-1, 1, 2)
    area, _ = cv2.intersectConvexConvex(a, b)
    return float(area)
