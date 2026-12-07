"""Find the page quadrilateral (visible and inferred corners) in a frame."""
from dataclasses import dataclass
from itertools import combinations

import cv2
import numpy as np

from .page_geometry import interior_angle, intersect, line_through, order_corners

WORK_WIDTH = 576
BORDER_FRACTION = 0.012       # corner is "visible" if farther than this from the frame edge
INK_DELTA = 30                # blackhat response that counts as ink
MIN_PAPER = 90                # darkest paper tone we accept
FLOOD_STEP = 4                # max brightness change between neighbouring page pixels
MIN_CORNER_ANGLE, MAX_CORNER_ANGLE = 50.0, 130.0
STRAIGHT_ANGLE = 140.0        # hull vertices flatter than this are not corners
A4_RATIO = 297.0 / 210.0


@dataclass
class Detection:
    corners: np.ndarray          # (4, 2) ordered corners, in working-image pixels
    side_lengths: tuple          # visible length of the side edges used for inference (px), or ()
    region: np.ndarray           # uint8 page mask (working size)
    ink: np.ndarray              # uint8 ink mask (working size)
    size: tuple                  # (width, height) of the working image


def _odd(value):
    value = int(round(value))
    return value if value % 2 else value + 1


def _kernel(base, scale, minimum=3):
    return max(minimum, _odd(base * scale))


def ellipse_kernel(size):
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))


def to_working_image(frame):
    image = frame
    if image.ndim == 2:
        image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    height, width = image.shape[:2]
    if width > WORK_WIDTH:
        factor = WORK_WIDTH / width
        image = cv2.resize(image, (WORK_WIDTH, round(height * factor)),
                           interpolation=cv2.INTER_AREA)
    return image


def find_ink(gray, scale):
    """Thin dark marks on a bright background (text), not large dark areas."""
    kernel = ellipse_kernel(_kernel(15, scale))
    closed = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, kernel)
    blackhat = closed.astype(np.int16) - gray.astype(np.int16)
    ink = ((blackhat > INK_DELTA) & (closed > MIN_PAPER)).astype(np.uint8)
    return ink, closed


def _largest_component(mask):
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if count <= 1:
        return None
    index = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    return (labels == index).astype(np.uint8)


def find_page_region(gray, scale):
    """Return (region, ink) or None. Region is the page area grown from the text."""
    ink, closed = find_ink(gray, scale)
    body = cv2.dilate(ink, ellipse_kernel(_kernel(35, scale)))
    body = cv2.morphologyEx(body, cv2.MORPH_OPEN, ellipse_kernel(_kernel(25, scale)))
    body = _largest_component(body)
    if body is None or body.sum() < 0.01 * body.size:
        return None
    ink_wide = cv2.dilate(ink, ellipse_kernel(3))
    paper_pixels = (body > 0) & (ink_wide == 0)
    if paper_pixels.sum() < 50:
        return None
    blurred = cv2.GaussianBlur(gray, (0, 0), 1.5)
    tone = float(np.median(blurred[paper_pixels]))
    if tone < MIN_PAPER:
        return None
    distance = cv2.distanceTransform(paper_pixels.astype(np.uint8), cv2.DIST_L2, 5)
    sy, sx = np.unravel_index(int(np.argmax(distance)), distance.shape)
    paper = blurred.copy()
    erased = cv2.dilate(ink, ellipse_kernel(5)) > 0
    paper[erased] = closed[erased]
    height, width = gray.shape
    flood_mask = np.zeros((height + 2, width + 2), np.uint8)
    flags = 4 | cv2.FLOODFILL_MASK_ONLY | (255 << 8)
    cv2.floodFill(paper.copy(), flood_mask, (int(sx), int(sy)), 0,
                  FLOOD_STEP, FLOOD_STEP, flags)
    region = flood_mask[1:-1, 1:-1]
    near_tone = np.abs(paper.astype(np.float32) - tone) < max(70.0, 0.55 * tone)
    region = (region > 0) & near_tone
    region = cv2.morphologyEx(region.astype(np.uint8), cv2.MORPH_CLOSE, ellipse_kernel(_kernel(15, scale)))
    region = cv2.morphologyEx(region, cv2.MORPH_OPEN, ellipse_kernel(_kernel(21, scale)))
    region = _largest_component(region)
    if region is None:
        return None
    contours, _ = cv2.findContours(region, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    filled = np.zeros_like(region)
    cv2.drawContours(filled, contours, -1, 1, cv2.FILLED)
    return filled, ink


def _on_border(point, width, height):
    margin = max(3.0, BORDER_FRACTION * width)
    return (point[0] <= margin or point[0] >= width - 1 - margin or
            point[1] <= margin or point[1] >= height - 1 - margin)


def _hull_polygon(region):
    contours, _ = cv2.findContours(region, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    hull = cv2.convexHull(max(contours, key=cv2.contourArea))
    perimeter = cv2.arcLength(hull, True)
    return cv2.approxPolyDP(hull, 0.015 * perimeter, True)[:, 0, :].astype(float)


def _drop_straight_vertices(poly):
    """Remove hull vertices that are almost on a straight line between their neighbours."""
    points = [p for p in poly]
    changed = True
    while changed and len(points) > 3:
        changed = False
        for i in range(len(points)):
            angle = interior_angle(points[i - 1], points[i], points[(i + 1) % len(points)])
            if angle >= STRAIGHT_ANGLE:
                del points[i]
                changed = True
                break
    return np.array(points)


def _longest_visible_run(flags):
    """(start, length) of the longest cyclic run of True in `flags`."""
    n = len(flags)
    if all(flags):
        return 0, n
    best = (0, 0)
    for start in range(n):
        if flags[start] and not flags[start - 1]:
            length = 0
            while flags[(start + length) % n]:
                length += 1
            if length > best[1]:
                best = (start, length)
    return best


def _inside(polygon, points, tolerance):
    quad = np.asarray(polygon, np.float32).reshape(-1, 1, 2)
    return all(cv2.pointPolygonTest(quad, (float(x), float(y)), True) >= -tolerance
               for x, y in points)


def detect_page(frame):
    """Return a Detection, or None when no page-like region is found."""
    image = to_working_image(frame)
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    height, width = gray.shape
    scale = min(1.0, width / WORK_WIDTH)
    found = find_page_region(gray, scale)
    if found is None:
        return None
    region, ink = found
    poly = _hull_polygon(region)
    poly = _drop_straight_vertices(poly)
    n = len(poly)
    if n < 3:
        return None
    visible = []
    for i in range(n):
        angle = interior_angle(poly[i - 1], poly[i], poly[(i + 1) % n])
        visible.append(not _on_border(poly[i], width, height) and
                       MIN_CORNER_ANGLE <= angle <= MAX_CORNER_ANGLE)
    start, length = _longest_visible_run(visible)
    chain = [poly[(start + k) % n] for k in range(length)]
    sides = ()
    if length >= 4:
        best = max(combinations(range(length), 4), key=lambda idx: cv2.contourArea(
            np.array([chain[j] for j in idx], np.float32)))
        corners = np.array([chain[j] for j in best])
    elif length == 3:
        before = poly[(start - 1) % n]
        after = poly[(start + 3) % n]
        a, z = chain[0], chain[2]
        missing = intersect(line_through(chain[2], after), line_through(before, chain[0]))
        if missing is None:
            missing = a + z - chain[1]
        corners = np.array([chain[0], chain[1], chain[2], missing])
    elif length == 2:
        a, z = chain
        before, after = poly[(start - 1) % n], poly[(start + 2) % n]
        edge = np.linalg.norm(z - a)
        dir_a = (before - a) / max(np.linalg.norm(before - a), 1e-9)
        dir_z = (after - z) / max(np.linalg.norm(after - z), 1e-9)
        sides = (float(np.linalg.norm(before - a)), float(np.linalg.norm(after - z)))
        body = np.argwhere(cv2.dilate(ink, ellipse_kernel(_kernel(35, scale))) > 0)[:, ::-1]
        hull_body = cv2.convexHull(body.astype(np.float32))[:, 0, :]
        corners = None
        for ratio in (1.0 / A4_RATIO, A4_RATIO):
            candidate = np.array([a, z, z + dir_z * edge * ratio, a + dir_a * edge * ratio])
            if _inside(order_corners(candidate), hull_body, 0.04 * width):
                corners = candidate
                break
        if corners is None:
            corners = np.array([a, z, z + dir_z * edge * A4_RATIO, a + dir_a * edge * A4_RATIO])
    else:
        return None
    return Detection(order_corners(corners), sides, region, ink, (width, height))
