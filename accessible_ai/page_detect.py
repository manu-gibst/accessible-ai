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
MAX_PAPER_SATURATION = 60     # HSV saturation (0-255): paper is near grey; skin and wood are not
MAX_TONE_SPREAD = 0.25        # interquartile range / median of the region's paper tone
FLOOD_STEP = 4                # max brightness change between neighbouring page pixels
EDGE_LOW, EDGE_HIGH = 20, 50  # Canny thresholds for the edges that bound the page region
MIN_CORNER_ANGLE, MAX_CORNER_ANGLE = 50.0, 130.0
STRAIGHT_ANGLE = 140.0        # hull vertices flatter than this are not corners
HULL_EPSILON = 0.005          # hull simplification, as a fraction of its perimeter
SEED_TONE = 0.15              # flood seeds lie within this fraction of the paper tone
SEED_SPACING = 16             # px between flood seeds (working size)
FIT_TOLERANCE = 0.01          # outline points this close to an edge (fraction of width) are fitted
FIT_TRIM_PX, FIT_TRIM = 10.0, 0.15  # edge ends left out of the fit: min(px, fraction of length)
FIT_MIN_POINTS = 8            # fewer outline points: keep the hull edge as it is
SIDE_SEEN_SLACK = 0.02        # an A4 guess may fall this short of a seen side edge (fraction of width)
CORNER_SNAP = 0.03            # fitted corner may move this far from the hull vertex (fraction of width)
A4_RATIO = 297.0 / 210.0


@dataclass
class Detection:
    corners: np.ndarray          # (4, 2) ordered corners, in working-image pixels
    side_lengths: tuple          # visible length of the side edges used for inference (px), or ()
    region: np.ndarray           # uint8 page mask (working size)
    ink: np.ndarray              # uint8 ink mask (working size)
    size: tuple                  # (width, height) of the working image
    guessed: tuple = (False,) * 4  # per corner: placed by the A4 prior or a parallelogram, not measured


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


def find_page_region(gray, scale, saturation=None):
    """Return (region, ink) or None. Region is the page area grown from the text.

    `saturation` (HSV S channel, same size) keeps the region on near-grey pixels.
    """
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
    colourless = None
    if saturation is not None:
        saturation = cv2.GaussianBlur(saturation, (0, 0), 1.5)
        if np.median(saturation[paper_pixels]) > MAX_PAPER_SATURATION:
            return None  # the "text" sits on a coloured surface, not on paper
        colourless = saturation <= MAX_PAPER_SATURATION
    paper = blurred.copy()
    erased = cv2.dilate(ink, ellipse_kernel(5)) > 0
    paper[erased] = closed[erased]
    height, width = gray.shape
    flood_mask = np.zeros((height + 2, width + 2), np.uint8)
    # Sharp brightness steps (page edges) stop the growth even where the background beyond
    # them has a paper-like tone, so the region cannot creep around a page edge.
    barrier = cv2.dilate(cv2.Canny(paper, EDGE_LOW, EDGE_HIGH), ellipse_kernel(3)) > 0
    flood_mask[1:-1, 1:-1] = barrier
    flags = 4 | cv2.FLOODFILL_MASK_ONLY | (255 << 8)
    # Seed from paper between the text lines all over the body: edges around the text can
    # wall off a single seed in a small pocket.
    seeds = paper_pixels & ~barrier & (np.abs(paper.astype(np.float32) - tone) < SEED_TONE * tone)
    step = max(4, _odd(SEED_SPACING * scale))
    for sy, sx in np.argwhere(seeds[::step, ::step]) * step:
        if flood_mask[sy + 1, sx + 1] == 0:
            cv2.floodFill(paper, flood_mask, (int(sx), int(sy)), 0,
                          FLOOD_STEP, FLOOD_STEP, flags)
    region = flood_mask[1:-1, 1:-1] == 255
    near_tone = np.abs(paper.astype(np.float32) - tone) < max(70.0, 0.55 * tone)
    region = (region > 0) & near_tone
    if colourless is not None:
        region &= colourless
    closed_region = cv2.morphologyEx(region.astype(np.uint8), cv2.MORPH_CLOSE,
                                     ellipse_kernel(_kernel(15, scale)))
    opening = ellipse_kernel(_kernel(21, scale))
    region = _largest_component(cv2.morphologyEx(closed_region, cv2.MORPH_OPEN, opening))
    if region is None:
        return None
    # The opening cuts thin leaks but also rounds the page corners; take the corners back
    # from the region as it was, within the opening's reach.
    region = _largest_component(closed_region & cv2.dilate(region, opening))
    # A sheet of paper is one evenly lit surface; a region spanning screens, walls and
    # objects of different tones is not a page.
    q1, median, q3 = np.percentile(blurred[(region > 0) & ~erased], (25, 50, 75))
    if q3 - q1 > MAX_TONE_SPREAD * median:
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
    return cv2.approxPolyDP(hull, HULL_EPSILON * perimeter, True)[:, 0, :].astype(float)


def _drop_straight_vertices(poly, size=None):
    """Remove hull vertices that are almost on a straight line between their neighbours.

    With `size` (width, height), a border vertex next to another border vertex is kept: it
    marks where a page edge leaves the frame, which is what an off-frame corner is inferred
    from. A border vertex between two inner ones is only a spur touching the border.
    """
    points = [p for p in poly]
    changed = True
    while changed and len(points) > 3:
        changed = False
        for i in range(len(points)):
            if size is not None and _on_border(points[i], *size) and (
                    _on_border(points[i - 1], *size) or
                    _on_border(points[(i + 1) % len(points)], *size)):
                continue
            angle = interior_angle(points[i - 1], points[i], points[(i + 1) % len(points)])
            if angle >= STRAIGHT_ANGLE:
                del points[i]
                changed = True
                break
    return np.array(points)


def _border_sides(point, width, height):
    margin = max(3.0, BORDER_FRACTION * width)
    sides = set()
    if point[0] <= margin:
        sides.add("left")
    if point[0] >= width - 1 - margin:
        sides.add("right")
    if point[1] <= margin:
        sides.add("top")
    if point[1] >= height - 1 - margin:
        sides.add("bottom")
    return sides


def _page_edges(poly, width, height):
    """Indices i of the hull edges poly[i] -> poly[i + 1] that are page edges.

    The others run along one side of the frame: there the page continues out of view.
    """
    n = len(poly)
    return [i for i in range(n)
            if not (_border_sides(poly[i], width, height) &
                    _border_sides(poly[(i + 1) % n], width, height))]


def _fit_edge(outline, p, q, width, height):
    """Endpoints of page edge p -> q moved onto a line fitted to the region outline along it.

    Hull vertices are poor guides for an edge's direction where the edge is short, for
    example where it leaves the frame soon after a corner: the outline is thinned out next to
    the frame border. The fit leaves out the edge's ends and anything near the border.
    """
    length = float(np.linalg.norm(q - p))
    if length < 1.0:
        return p, q
    along = (q - p) / length
    across = np.array([-along[1], along[0]])
    offset = outline - p
    t, distance = offset @ along, np.abs(offset @ across)
    trim = min(FIT_TRIM_PX, FIT_TRIM * length)
    margin = 2 * max(3.0, BORDER_FRACTION * width)
    keep = ((distance <= max(3.0, FIT_TOLERANCE * width)) & (t >= trim) & (t <= length - trim) &
            (outline[:, 0] > margin) & (outline[:, 0] < width - 1 - margin) &
            (outline[:, 1] > margin) & (outline[:, 1] < height - 1 - margin))
    if keep.sum() < FIT_MIN_POINTS:
        return p, q
    vx, vy, x0, y0 = cv2.fitLine(outline[keep].astype(np.float32), cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
    direction, origin = np.array([vx, vy], float), np.array([x0, y0], float)
    return tuple(origin + direction * float(np.dot(r - origin, direction)) for r in (p, q))


def _off_frame_corner(p0, p1, q0, q1, width, height):
    """Where page edge p0->p1 (leaving the frame at p1) meets page edge q0->q1 (entering
    at q0), or None when they do not meet in a page-corner-like way out of view."""
    corner = intersect(line_through(p0, p1), line_through(q0, q1))
    if corner is None:
        return None
    if np.dot(corner - p1, p1 - p0) < 0 or np.dot(q0 - corner, q1 - q0) < 0:
        return None  # they meet behind the frame-border points, not beyond them
    reach = max(width, height)
    if not (-reach <= corner[0] <= width + reach and -reach <= corner[1] <= height + reach):
        return None
    if not MIN_CORNER_ANGLE <= interior_angle(p0, corner, q1) <= MAX_CORNER_ANGLE:
        return None
    return corner


def _longest_run(items):
    """(start, length) of the longest cyclic run of non-None entries in `items`."""
    n = len(items)
    flags = [item is not None for item in items]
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
    saturation = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)[..., 1]
    height, width = gray.shape
    scale = min(1.0, width / WORK_WIDTH)
    found = find_page_region(gray, scale, saturation)
    if found is None:
        return None
    region, ink = found
    poly = _hull_polygon(region)
    poly = _drop_straight_vertices(poly, (width, height))
    n = len(poly)
    if n < 3:
        return None
    # Corners sit between consecutive page edges: at their shared vertex, or out of view
    # where the two edges, continued past the frame border, meet.
    edges = _page_edges(poly, width, height)
    if len(edges) < 2:
        return None
    contours, _ = cv2.findContours(region, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    outline = max(contours, key=len)[:, 0, :].astype(float)
    fitted = {i: _fit_edge(outline, poly[i], poly[(i + 1) % n], width, height) for i in edges}
    found_corners = []
    for k, i in enumerate(edges):
        j = edges[(k + 1) % len(edges)]
        if j == (i + 1) % n:
            corner = intersect(line_through(*fitted[i]), line_through(*fitted[j]))
            near = corner is not None and np.linalg.norm(corner - poly[j]) <= CORNER_SNAP * width
            found_corners.append(corner if near else poly[j])
        else:
            found_corners.append(_off_frame_corner(*fitted[i], *fitted[j], width, height))
    start, length = _longest_run(found_corners)
    chain = [found_corners[(start + k) % len(edges)] for k in range(length)]
    closed = length == len(edges)
    sides = ()
    guesses = []
    if length >= 4:
        best = max(combinations(range(length), 4), key=lambda idx: cv2.contourArea(
            np.array([chain[j] for j in idx], np.float32)))
        corners = np.array([chain[j] for j in best])
    elif length == 3 and not closed:
        guesses = [chain[0] + chain[2] - chain[1]]
        corners = np.array([chain[0], chain[1], chain[2], guesses[0]])
    elif length == 2 and not closed:
        a, z = chain
        # The page edges leaving the two corners, away from the edge between them.
        before = fitted[edges[start]][0]
        after = fitted[edges[(start + 2) % len(edges)]][1]
        edge = np.linalg.norm(z - a)
        dir_a = (before - a) / max(np.linalg.norm(before - a), 1e-9)
        dir_z = (after - z) / max(np.linalg.norm(after - z), 1e-9)
        sides = (float(np.linalg.norm(before - a)), float(np.linalg.norm(after - z)))
        body = np.argwhere(cv2.dilate(ink, ellipse_kernel(_kernel(35, scale))) > 0)[:, ::-1]
        hull_body = cv2.convexHull(body.astype(np.float32))[:, 0, :]
        corners = None
        for ratio in (1.0 / A4_RATIO, A4_RATIO):
            # The page reaches at least as far as its side edges are seen to run.
            if edge * ratio < max(sides) - SIDE_SEEN_SLACK * width:
                continue
            candidate = np.array([a, z, z + dir_z * edge * ratio, a + dir_a * edge * ratio])
            if _inside(order_corners(candidate), hull_body, 0.04 * width):
                corners = candidate
                break
        if corners is None:
            reach = max(edge * A4_RATIO, max(sides))
            corners = np.array([a, z, z + dir_z * reach, a + dir_a * reach])
        guesses = [corners[2], corners[3]]
    else:
        return None
    corners = order_corners(corners)
    guessed = tuple(any(np.allclose(c, g) for g in guesses) for c in corners)
    return Detection(corners, sides, region, ink, (width, height), guessed)
