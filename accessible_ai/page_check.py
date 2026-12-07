"""Page-framing check for a photographed A4 page. See the design spec."""
from dataclasses import dataclass

try:
    import cv2
    import numpy as np
except ImportError:  # the app must still start without OpenCV
    cv2 = np = None

AVAILABLE = cv2 is not None

if AVAILABLE:
    from .page_detect import BORDER_FRACTION, WORK_WIDTH, detect_page, ellipse_kernel
    from .page_geometry import (A4_LONG_MM, A4_SHORT_MM, PX_PER_MM, convex_intersection_area,
                               flat_dimensions, interior_angle, intersect, line_through,
                               rect_poly)


@dataclass(frozen=True)
class Thresholds:
    content_fraction: float = 0.90
    aspect_tolerance: float = 0.30
    min_angle: float = 55.0
    max_angle: float = 125.0
    min_visible_edge: float = 0.25     # of min(frame width, frame height)
    min_side_edge: float = 0.15        # of min(frame width, frame height)
    max_side_divergence: float = 35.0  # degrees
    seen_gap_mm: float = 10.0
    default_margin_mm: float = 20.0
    cut_text_cover: float = 0.06       # of a frame side's length


THRESHOLDS = Thresholds()
PAGE_EDGE_CLEARANCE = 12   # px (working size); ink this close to the page outline is not text


@dataclass(frozen=True)
class PageCheck:
    ok: bool
    corners: tuple | None = None            # 4 (x, y) frame fractions, clockwise from nearest top-left
    visible: tuple | None = None            # 4 bools, same order
    inferred: bool = False
    content_fraction: float | None = None
    content_corners: tuple | None = None
    cut_text: bool = False
    plausible: bool = False                 # a real-looking page with adjacent measured corners


NOT_FOUND = PageCheck(ok=False)


def _is_visible(point, width, height):
    margin = max(3.0, BORDER_FRACTION * width)
    return bool(margin <= point[0] <= width - 1 - margin and
                margin <= point[1] <= height - 1 - margin)


def _angles_ok(corners, thr):
    return all(thr.min_angle <= interior_angle(corners[i - 1], corners[i], corners[(i + 1) % 4])
               <= thr.max_angle for i in range(4))


def _aspect_ok(corners, thr):
    c = corners
    across = (np.linalg.norm(c[1] - c[0]) + np.linalg.norm(c[2] - c[3])) / 2
    down = (np.linalg.norm(c[2] - c[1]) + np.linalg.norm(c[3] - c[0])) / 2
    if min(across, down) < 1e-6:
        return False
    ratio = max(across, down) / min(across, down)
    target = A4_LONG_MM / A4_SHORT_MM
    return abs(ratio - target) <= thr.aspect_tolerance * target


def _two_corner_ok(corners, measured, size, detection, thr):
    width, height = size
    unit = min(width, height)
    i = next(k for k in range(4) if measured[k] and measured[(k + 1) % 4])
    a, z = corners[i], corners[(i + 1) % 4]
    far_z, far_a = corners[(i + 2) % 4], corners[(i + 3) % 4]
    if np.linalg.norm(z - a) < thr.min_visible_edge * unit:
        return False
    if detection.side_lengths and min(detection.side_lengths) < thr.min_side_edge * unit:
        return False
    d1, d2 = far_a - a, far_z - z
    cosine = np.dot(d1, d2) / max(np.linalg.norm(d1) * np.linalg.norm(d2), 1e-9)
    if np.degrees(np.arccos(np.clip(cosine, -1, 1))) > thr.max_side_divergence:
        return False
    cross = intersect(line_through(a, far_a), line_through(z, far_z))
    return not (cross is not None and 0 <= cross[0] <= width and 0 <= cross[1] <= height)


def _axis_extent(valid_fraction, ink_present, length, thr):
    """Content extent (flat px) along one axis, or None when nothing of the page is in frame."""
    valid = np.where(valid_fraction >= 0.5)[0]
    if valid.size == 0:
        return None
    v_lo, v_hi = int(valid[0]), int(valid[-1] + 1)
    default = thr.default_margin_mm * PX_PER_MM
    ink = np.where(ink_present)[0]
    if ink.size == 0:
        return float(default), float(length - default)
    i_lo, i_hi = int(ink[0]), int(ink[-1] + 1)
    edge_tol, gap = 3 * PX_PER_MM, thr.seen_gap_mm * PX_PER_MM
    lo_edge, hi_edge = v_lo <= edge_tol, v_hi >= length - edge_tol
    lo_seen = lo_edge or (i_lo - v_lo) >= gap
    hi_seen = hi_edge or (v_hi - i_hi) >= gap
    lo = float(i_lo) if lo_seen else (float(length - i_hi) if hi_seen and hi_edge else float(default))
    hi = float(i_hi) if hi_seen else (float(length - i_lo) if lo_seen and lo_edge else float(length - default))
    # The content box always holds the ink that is seen, even past an assumed margin.
    lo, hi = min(lo, float(i_lo)), max(hi, float(i_hi))
    if lo >= hi:
        return float(default), float(length - default)
    return lo, hi


def measure_content(corners, ink, size, thr=THRESHOLDS):
    """(content_fraction, content_corners_px) for ordered `corners` in working pixels."""
    width, height = size
    width_mm, height_mm = flat_dimensions(corners)
    flat_w, flat_h = int(width_mm * PX_PER_MM), int(height_mm * PX_PER_MM)
    destination = np.float32([[0, 0], [flat_w, 0], [flat_w, flat_h], [0, flat_h]])
    matrix = cv2.getPerspectiveTransform(np.float32(corners), destination)
    flat_ink = cv2.warpPerspective(ink * 255, matrix, (flat_w, flat_h), flags=cv2.INTER_NEAREST) > 0
    valid = cv2.warpPerspective(np.full((height, width), 255, np.uint8), matrix, (flat_w, flat_h),
                                flags=cv2.INTER_NEAREST) > 0
    flat_ink &= valid
    x_extent = _axis_extent(valid.mean(axis=0), flat_ink.sum(axis=0) >= 3, flat_w, thr)
    y_extent = _axis_extent(valid.mean(axis=1), flat_ink.sum(axis=1) >= 3, flat_h, thr)
    if x_extent is None or y_extent is None:
        return 0.0, None
    box = rect_poly(x_extent[0], y_extent[0], x_extent[1], y_extent[1])
    frame = cv2.perspectiveTransform(np.float32([[[0, 0], [width, 0], [width, height], [0, height]]]),
                                     matrix)[0]
    area = float((x_extent[1] - x_extent[0]) * (y_extent[1] - y_extent[0]))
    fraction = min(1.0, convex_intersection_area(frame, box) / area) if area > 0 else 0.0
    back = cv2.perspectiveTransform(box.reshape(1, -1, 2), np.linalg.inv(matrix))[0]
    return fraction, back


def text_ink(ink, corners):
    """Ink without the band along the page outline (also its out-of-view part).

    Where a page edge leaves the frame or runs close to the frame border, the dark sliver
    between page edge and frame border looks like ink; text keeps a margin from the edge.
    """
    outline = np.zeros_like(ink)
    cv2.polylines(outline, [np.round(corners).astype(np.int32)], True, 1,
                  thickness=2 * PAGE_EDGE_CLEARANCE + 1)
    return ink * (outline == 0)


def cut_text_cover(ink, region, box=None):
    """Largest share of one frame side that text ink touches inside the content box.

    A text line that the frame chops lengthwise (running off the top or bottom of a
    portrait page) covers a long stretch of the frame border. A few line ends touching a
    side border do not: the content fraction accounts for those. With `box` (the content
    box in working pixels) only the frame border near the content box counts.
    """
    inside = cv2.erode(region, ellipse_kernel(5))
    marks = ((ink > 0) & (inside > 0)).astype(np.uint8)
    if box is not None:
        zone = np.zeros_like(marks)
        cv2.fillConvexPoly(zone, np.round(box).astype(np.int32), 1)
        reach = max(3, int(round(BORDER_FRACTION * marks.shape[1])))
        marks &= cv2.dilate(zone, ellipse_kernel(2 * reach + 1))
    sides = (marks[:2].any(axis=0), marks[-2:].any(axis=0),
             marks[:, :2].any(axis=1), marks[:, -2:].any(axis=1))
    return float(max(side.mean() for side in sides))


def check_page(frame, thr=THRESHOLDS):
    """Check a BGR or grayscale uint8 frame of any size."""
    if not AVAILABLE:
        return NOT_FOUND
    detection = detect_page(frame)
    if detection is None:
        return NOT_FOUND
    width, height = detection.size
    corners = detection.corners
    visible = tuple(_is_visible(c, width, height) for c in corners)
    scale = np.array([width, height], float)
    as_fractions = tuple((float(x), float(y)) for x, y in corners / scale)
    # A guessed corner (A4 prior, parallelogram) is never a measured one, even if it lands
    # inside the frame.
    guessed = tuple(detection.guessed)
    measured = tuple(v and not g for v, g in zip(visible, guessed))
    adjacent = any(measured[i] and measured[(i + 1) % 4] for i in range(4))
    plausible = adjacent and _angles_ok(corners, thr)
    # Four found corners (visible, or out of view where two seen page edges meet) are checked
    # as a whole page; a far pair placed by the A4 prior needs the two-corner checks instead
    # (its aspect ratio holds by construction).
    if plausible and not detection.side_lengths:
        plausible = _aspect_ok(corners, thr)
    elif plausible:
        plausible = _two_corner_ok(corners, measured, detection.size, detection, thr)
    fraction, box = (0.0, None)
    ink = text_ink(detection.ink, corners)
    if plausible:
        fraction, box = measure_content(corners, ink, detection.size, thr)
    cut = plausible and cut_text_cover(ink, detection.region, box) >= thr.cut_text_cover
    content_corners = (tuple((float(x), float(y)) for x, y in box / scale)
                       if box is not None else None)
    return PageCheck(
        ok=bool(plausible and fraction >= thr.content_fraction and not cut),
        corners=as_fractions, visible=visible, inferred=not all(measured),
        content_fraction=float(fraction), content_corners=content_corners, cut_text=bool(cut),
        plausible=bool(plausible))


def page_outline(result):
    """The four corners (frame fractions) when all of them were measured inside the frame
    and the page looks plausible; otherwise None. This drives the live camera indicator, so
    it does not ask for the content fraction a finished photo needs."""
    if result.corners is None or not result.plausible or result.inferred:
        return None
    return result.corners if all(result.visible) else None


def live_outline(data):
    """page_outline for one live JPEG frame (bytes); None when OpenCV or the frame is bad."""
    if not AVAILABLE:
        return None
    frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    return None if frame is None else page_outline(check_page(frame))


def image_width(data):
    """Pixel width from a PNG or JPEG header, or None when it cannot be read cheaply."""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        return int.from_bytes(data[16:20], "big")
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 <= len(data) and data[i] == 0xFF:
            marker = data[i + 1]
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                return int.from_bytes(data[i + 7:i + 9], "big")
            i += 2 + int.from_bytes(data[i + 2:i + 4], "big")
    return None


_REDUCED = ((8, "IMREAD_REDUCED_COLOR_8"), (4, "IMREAD_REDUCED_COLOR_4"),
            (2, "IMREAD_REDUCED_COLOR_2"))


def decode_flag(width):
    """The cheapest decode that still leaves the image at least WORK_WIDTH wide."""
    if width:
        for factor, name in _REDUCED:
            if width // factor >= WORK_WIDTH:
                return getattr(cv2, name)
    return cv2.IMREAD_COLOR


def check_page_png(data):
    """Decode PNG/JPEG bytes once, reduced as far as the working size allows, then check."""
    if not AVAILABLE:
        return NOT_FOUND
    frame = cv2.imdecode(np.frombuffer(data, np.uint8), decode_flag(image_width(data)))
    return NOT_FOUND if frame is None else check_page(frame)
