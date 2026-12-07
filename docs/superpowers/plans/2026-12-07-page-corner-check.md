# Page-Corner Photo Check Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** After a camera photo is staged, tell the user ("Photo OK" / "Retake photo") whether the A4 page is well enough in frame, and draw the detected page outline, corners and content box on the photo in the browser window.

**Architecture:** A pure OpenCV/numpy module (`page_check`) finds the page quadrilateral anchored on its printed text, infers off-frame corners from the A4 shape, and measures how much of the page's text area is inside the frame. The server stores the result with the staged photo and sends it as a separate `page_check` message after the immediate `image_preview`; the phone page draws it as an SVG overlay on the letterboxed preview. Advisory only: Submit photo is never blocked.

**Tech Stack:** Python 3.11+ (venv is 3.14), OpenCV (`opencv-python-headless`), numpy, `websockets`, `unittest`, Playwright (E2E), plain HTML/JS.

**Spec:** `docs/superpowers/specs/2026-12-07-page-corner-check-design.md` (draft v3).

## Global Constraints

Every task's requirements implicitly include these (values copied from the spec and `AGENTS.md`):

- **Dependencies:** OpenCV (`opencv-python-headless`) and numpy only. No ML model, no model weights.
- **Warn, never block:** the result is advisory. **Submit photo** stays enabled whatever the verdict.
- **Verdict text is exactly** `Photo OK` or `Retake photo`. No other reason text. The drawn overlay is the explanation.
- **Pass rule:** page found, AND at least two adjacent corners visible, AND plausible fit, AND content fraction >= 0.90, AND no cut-text guard hit. The gate stays: one visible corner or none fails.
- **Visible corner:** inside the frame with a margin of about 1 % of the frame size; otherwise *inferred*.
- **Corner order:** clockwise (on screen) starting at the corner nearest the frame's top-left, relative to the frame, not the page. Coordinates are fractions of the frame and may lie outside [0, 1].
- **Preview is not delayed:** `image_preview` goes out immediately; the check result follows as a separate `page_check` message tagged with `capture_id`.
- **The app must start if OpenCV fails to import:** the check is disabled (no overlay, no verdict), staging works.
- **Privacy:** no image bytes or detection output in logs beyond the fact that a check failed; nothing persisted; no real user photos in repo fixtures. Benchmark photos live only in git-ignored `.runtime/quality-bench/`.
- **Tests:** `unittest`; run from the repo root with the project venv (`.\.venv\Scripts\python -m unittest ...`). Browser E2E uses `--demo` and spends no model usage. Do not run requests that call a live model, `scripts/host_cloudflare.py`, or desktop-hook/native typing tests.
- **Out of scope:** XIAO/phone "retake" buzz (needs firmware), blur/crispness checking, handwritten or non-A4 pages, building the live-feed check.
- **Commits:** follow the repo attribution trailer in your commit messages. Commit only when running this plan with the user's go-ahead.

## Status of the starting code (read first)

The module code in Tasks 2-5 was prototyped and run before this plan was written. Everything below passes its own 30 unit tests on **synthetic** scenes. On the **13 real benchmark photos** the prototype matches only **7/13 labels**: all 7 bad photos are correctly rejected, and **all 6 good photos are wrongly rejected**. Task 6 exists to close that gap and is a hard gate: do not integrate (Tasks 7-9) as "done" until it passes. Baseline from `scripts/page_bench.py`:

```
label photo      verdict visible  frac cut
good  162ef2ea91 RETAKE  V..V     0.66 yes   <-- MISMATCH
good  46d6306264 RETAKE  .VV.     0.62 yes   <-- MISMATCH
good  5f97750109 RETAKE  VVVV     1.00 yes   <-- MISMATCH
good  97aeb0b58d RETAKE  -           -  no   <-- MISMATCH
good  b91ec9f9a3 RETAKE  -           -  no   <-- MISMATCH
good  fef67eee87 RETAKE  -           -  no   <-- MISMATCH
bad   (all 7)    RETAKE                         (correct)
7/13 verdicts match their labels
```

The server and browser code in Tasks 7-9 was written against the current code but **not executed**; run its tests as you go.

## File Structure

| File | Responsibility |
|---|---|
| `accessible_ai/page_geometry.py` (create) | Pure geometry: corner ordering, lines, A4 flat size, convex intersection. |
| `accessible_ai/page_detect.py` (create) | Image to page quadrilateral: text body, page region growth, hull, visible/inferred corners. |
| `accessible_ai/page_check.py` (create) | Public API (`PageCheck`, `check_page`, `check_page_png`), gate, plausibility, content box and fraction, cut-text guard, `Thresholds`. Guards the OpenCV import. |
| `scripts/page_bench.py` (create) | Runs a `good/`+`bad/` folder, prints table and confusion matrix, writes overlays. |
| `tests/page_synth.py` (create) | Synthetic A4 page scenes (no real photos). |
| `tests/test_page_geometry.py`, `test_page_detect.py`, `test_page_check.py`, `test_page_bench.py` (create) | Unit tests. |
| `accessible_ai/server.py` (modify) | `StagedPhoto` dataclass; `page_checker` hook; `page_check` message flow. |
| `accessible_ai/__main__.py` (modify) | Passes the real checker to `Application`. |
| `accessible_ai/web/index.html` (modify) | SVG overlay, verdict text, letterbox-aware layout. |
| `tests/test_server.py`, `tests/e2e_browser.py` (modify) | Server flow tests; browser overlay tests. |
| `pyproject.toml`, `run.cmd`, `README.md`, `AGENTS.md` (modify) | Dependencies, launcher, docs. |

---

### Task 1: Dependencies and launcher

**Files:**
- Modify: `pyproject.toml:9`
- Modify: `run.cmd`
- Commit (already written): `docs/superpowers/specs/2026-12-07-page-corner-check-design.md`, this plan

**Interfaces:**
- Produces: `cv2` and `numpy` importable in `.venv`; `run.cmd` installs them for existing virtual environments.

- [ ] **Step 1: Add the dependencies**

In `pyproject.toml`, replace the `dependencies` line:

```toml
dependencies = ["Pillow>=11,<13", "websockets>=15,<17", "pypdf>=6,<7",
                "numpy>=2,<3", "opencv-python-headless>=4.10,<6"]
```

- [ ] **Step 2: Fix the launcher so existing venvs get the new dependencies**

`run.cmd` only installs when `accessible-ai` is missing, so add a second check. Insert after the existing `pip show accessible-ai` block:

```bat
".venv\Scripts\python.exe" -m pip show opencv-python-headless >nul 2>&1
if errorlevel 1 (
    echo Installing page-check dependencies...
    ".venv\Scripts\python.exe" -m pip install -e .
    if errorlevel 1 exit /b 1
)
```

- [ ] **Step 3: Install and verify**

Run: `.\.venv\Scripts\python -m pip install -e .`
Then: `.\.venv\Scripts\python -c "import cv2, numpy; print(cv2.__version__, numpy.__version__)"`
Expected: two version numbers, no error.

- [ ] **Step 4: Verify the launcher repairs an existing venv**

Run: `.\.venv\Scripts\python -m pip uninstall -y opencv-python-headless`
Then: `.\run.cmd --help`
Expected: prints `Installing page-check dependencies...`, reinstalls, then shows the app's help text. Run the `import cv2` line from Step 3 again to confirm.

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml run.cmd docs/superpowers/specs/2026-12-07-page-corner-check-design.md docs/superpowers/plans/2026-12-07-page-corner-check.md
git commit -m "build: add OpenCV and numpy for the page check; spec and plan"
```

---

### Task 2: Geometry helpers

**Files:**
- Create: `accessible_ai/page_geometry.py`
- Test: `tests/test_page_geometry.py`

**Interfaces:**
- Produces (used by Tasks 3-4):
  - `order_corners(points) -> np.ndarray (4,2)`
  - `interior_angle(prev_pt, pt, next_pt) -> float` (degrees)
  - `line_through(p, q) -> (a, b, c) | None`; `intersect(l1, l2) -> np.ndarray | None`
  - `flat_dimensions(corners) -> (width_mm, height_mm)`
  - `rect_poly(x0, y0, x1, y1) -> np.ndarray`; `convex_intersection_area(poly_a, poly_b) -> float`
  - constants `A4_SHORT_MM = 210.0`, `A4_LONG_MM = 297.0`, `PX_PER_MM = 2`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_page_geometry.py`:

```python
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
```

- [ ] **Step 2: Run to verify failure**

Run: `.\.venv\Scripts\python -m unittest tests.test_page_geometry -v`
Expected: ERROR, `ModuleNotFoundError: No module named 'accessible_ai.page_geometry'`.

- [ ] **Step 3: Implement**

Create `accessible_ai/page_geometry.py`:

```python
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
```

- [ ] **Step 4: Run to verify pass**

Run: `.\.venv\Scripts\python -m unittest tests.test_page_geometry -v`
Expected: 6 tests, OK.

- [ ] **Step 5: Commit**

```bash
git add accessible_ai/page_geometry.py tests/test_page_geometry.py
git commit -m "feat: page geometry helpers"
```

---

### Task 3: Page detection (visible and inferred corners)

**Files:**
- Create: `accessible_ai/page_detect.py`
- Create: `tests/page_synth.py` (synthetic scenes, reused by Tasks 4-5, 9)
- Test: `tests/test_page_detect.py`

**Interfaces:**
- Consumes: Task 2's `order_corners`, `interior_angle`, `intersect`, `line_through`.
- Produces:
  - `detect_page(frame: np.ndarray) -> Detection | None`
  - `Detection(corners: (4,2) working-px ordered corners, side_lengths: tuple, region: uint8 mask, ink: uint8 mask, size: (width, height))`
  - `BORDER_FRACTION = 0.012`, `ellipse_kernel(size)`
  - Test helpers `render_scene(corners, size=(576, 1024), background="plain"|"lamp"|"screen"|"clutter", vignette=False, seed=0, lines=38, rotate=0)` and `a4_quad(center, width=0.70, angle=0.0, size=(576, 1024), landscape=False)`.

`side_lengths` is the visible length (working px) of the two page side edges when only two adjacent corners are visible, else `()`.

- [ ] **Step 1: Create the synthetic scene helper**

Create `tests/page_synth.py`:

```python
"""Synthetic A4 page scenes for tests. No real photos."""
import cv2
import numpy as np

PX_PER_MM = 3


def flat_page(seed=0, lines=38, margin_mm=20):
    rng = np.random.default_rng(seed)
    w, h = 210 * PX_PER_MM, 297 * PX_PER_MM
    page = np.full((h, w, 3), 238, np.uint8)
    y = margin_mm * PX_PER_MM + 14
    letters = list("abcdefghilmnoprstu")
    for _ in range(lines):
        if y > h - margin_mm * PX_PER_MM:
            break
        words = ["".join(rng.choice(letters, size=int(rng.integers(2, 8))))
                 for _ in range(int(rng.integers(5, 9)))]
        cv2.putText(page, " ".join(words), (margin_mm * PX_PER_MM, y),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.62, (40, 40, 40), 1, cv2.LINE_AA)
        y += 9 * PX_PER_MM
    return page


def render_scene(corners, size=(576, 1024), background="plain", vignette=False,
                 seed=0, lines=38, rotate=0):
    """corners: 4 (x, y) frame fractions for the flat page's TL, TR, BR, BL.
    rotate: number of 90-degree turns applied to the flat page first."""
    w, h = size
    page = np.rot90(flat_page(seed, lines), rotate).copy()
    ph, pw = page.shape[:2]
    src = np.float32([[0, 0], [pw, 0], [pw, ph], [0, ph]])
    dst = np.float32([[x * w, y * h] for x, y in corners])
    matrix = cv2.getPerspectiveTransform(src, dst)
    rng = np.random.default_rng(seed + 1)
    bg = np.clip(28 + rng.normal(0, 3, (h, w, 3)), 0, 255).astype(np.uint8)
    if background == "lamp":
        cv2.ellipse(bg, (w // 2, int(h * 0.04)), (70, 16), 0, 0, 360, (255, 255, 255), -1)
        bg = cv2.GaussianBlur(bg, (0, 0), 6)
    elif background == "screen":
        cv2.rectangle(bg, (0, int(h * 0.60)), (int(w * 0.40), int(h * 0.80)), (190, 170, 150), -1)
    elif background == "clutter":
        cv2.rectangle(bg, (60, 200), (400, 520), (170, 150, 130), -1)
        cv2.rectangle(bg, (100, 600), (300, 760), (90, 90, 90), -1)
    warped = cv2.warpPerspective(page, matrix, (w, h), flags=cv2.INTER_LINEAR)
    mask = cv2.warpPerspective(np.full((ph, pw), 255, np.uint8), matrix, (w, h))
    scene = np.where(mask[..., None] > 0, warped, bg).astype(np.float32)
    if vignette:
        yy, xx = np.mgrid[0:h, 0:w]
        radius = np.hypot((xx - w * 0.5) / (w * 0.7), (yy - h * 0.45) / (h * 0.7))
        scene *= np.clip(1.15 - 0.8 * radius ** 1.5, 0.25, 1.0)[..., None]
    scene = cv2.GaussianBlur(np.clip(scene, 0, 255).astype(np.uint8), (0, 0), 0.8)
    return scene


def a4_quad(center, width=0.70, angle=0.0, size=(576, 1024), landscape=False):
    """Corners (TL, TR, BR, BL as frame fractions) of an exact-A4 page.

    center: (x, y) frame fractions. width: page width as a fraction of the frame width.
    angle: degrees clockwise. landscape: page is wider than tall.
    """
    w, h = size
    page_w = width * w
    page_h = page_w * (210 / 297 if landscape else 297 / 210)
    half = np.array([[-page_w / 2, -page_h / 2], [page_w / 2, -page_h / 2],
                     [page_w / 2, page_h / 2], [-page_w / 2, page_h / 2]])
    theta = np.radians(angle)
    rotation = np.array([[np.cos(theta), -np.sin(theta)], [np.sin(theta), np.cos(theta)]])
    points = half @ rotation.T + np.array([center[0] * w, center[1] * h])
    return [(float(x / w), float(y / h)) for x, y in points]
```

- [ ] **Step 2: Write the failing tests**

Create `tests/test_page_detect.py`:

```python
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
```

- [ ] **Step 3: Run to verify failure**

Run: `.\.venv\Scripts\python -m unittest tests.test_page_detect -v`
Expected: ERROR, `ModuleNotFoundError: No module named 'accessible_ai.page_detect'`.

- [ ] **Step 4: Implement**

Create `accessible_ai/page_detect.py`:

```python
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
```

- [ ] **Step 5: Run to verify pass**

Run: `.\.venv\Scripts\python -m unittest tests.test_page_detect -v`
Expected: 10 tests, OK. Measured corner errors on these scenes were about 0.01 for full pages, about 0.08 for the one-corner-off scene (hence its 0.10 tolerance).

- [ ] **Step 6: Commit**

```bash
git add accessible_ai/page_detect.py tests/page_synth.py tests/test_page_detect.py
git commit -m "feat: detect the A4 page quadrilateral with visible and inferred corners"
```

---

### Task 4: Verdict, content fraction and cut-text guard

**Files:**
- Create: `accessible_ai/page_check.py`
- Test: `tests/test_page_check.py`

**Interfaces:**
- Consumes: Task 3's `detect_page`, `Detection`, `BORDER_FRACTION`, `ellipse_kernel`; Task 2's geometry.
- Produces (used by Tasks 5-8):
  - `PageCheck(ok: bool, corners: tuple|None, visible: tuple|None, inferred: bool, content_fraction: float|None, content_corners: tuple|None, cut_text: bool)`, frozen dataclass of plain Python types (JSON-serializable via `dataclasses.asdict`)
  - `NOT_FOUND = PageCheck(ok=False)`
  - `check_page(frame: np.ndarray, thr=THRESHOLDS) -> PageCheck`
  - `check_page_png(data: bytes) -> PageCheck` (decodes once, at reduced size)
  - `AVAILABLE: bool` (False when OpenCV cannot be imported; then both functions return `NOT_FOUND`)
  - `Thresholds` dataclass and `THRESHOLDS` (all tolerances in one place)

- [ ] **Step 1: Write the failing tests**

Create `tests/test_page_check.py`:

```python
import dataclasses
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

import cv2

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

    def test_text_cut_at_the_side_fails(self):
        result = check_page(render_scene(a4_quad((0.66, 0.60), angle=8)))
        self.assertFalse(result.ok)
        self.assertEqual(result.visible, (True, False, True, True))
        self.assertTrue(result.cut_text)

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

    def test_missing_opencv_disables_the_check_instead_of_crashing(self):
        with mock.patch.object(page_check, "AVAILABLE", False):
            self.assertEqual(check_page(render_scene(a4_quad((0.5, 0.45)))), NOT_FOUND)
            self.assertEqual(check_page_png(b"anything"), NOT_FOUND)

    def test_result_is_json_serializable(self):
        result = check_page(render_scene(a4_quad((0.5, 0.45))))
        decoded = json.loads(json.dumps(dataclasses.asdict(result)))
        self.assertEqual(decoded["ok"], True)
        self.assertEqual(len(decoded["corners"]), 4)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run to verify failure**

Run: `.\.venv\Scripts\python -m unittest tests.test_page_check -v`
Expected: ERROR, `ImportError: cannot import name 'page_check' from 'accessible_ai'`.

- [ ] **Step 3: Implement**

Create `accessible_ai/page_check.py`:

```python
"""Page-framing check for a photographed A4 page. See the design spec."""
from dataclasses import dataclass

try:
    import cv2
    import numpy as np
except ImportError:  # the app must still start without OpenCV
    cv2 = np = None

AVAILABLE = cv2 is not None

if AVAILABLE:
    from .page_detect import BORDER_FRACTION, detect_page, ellipse_kernel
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
    cut_text_words: int = 1


THRESHOLDS = Thresholds()


@dataclass(frozen=True)
class PageCheck:
    ok: bool
    corners: tuple | None = None            # 4 (x, y) frame fractions, clockwise from nearest top-left
    visible: tuple | None = None            # 4 bools, same order
    inferred: bool = False
    content_fraction: float | None = None
    content_corners: tuple | None = None
    cut_text: bool = False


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


def _two_corner_ok(corners, visible, size, detection, thr):
    width, height = size
    unit = min(width, height)
    i = next(k for k in range(4) if visible[k] and visible[(k + 1) % 4])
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


def count_cut_words(ink, region):
    """Word-sized ink clusters on the page that touch the frame border."""
    inside = cv2.erode(region, ellipse_kernel(5))
    marks = ((ink > 0) & (inside > 0)).astype(np.uint8)
    marks = cv2.dilate(marks, cv2.getStructuringElement(cv2.MORPH_RECT, (9, 3)))
    edge = np.zeros_like(marks)
    edge[:2, :] = edge[-2:, :] = 1
    edge[:, :2] = edge[:, -2:] = 1
    count, labels, stats, _ = cv2.connectedComponentsWithStats(marks, connectivity=8)
    touching = set(np.unique(labels[(edge > 0) & (marks > 0)])) - {0}
    return sum(1 for index in touching if stats[index, cv2.CC_STAT_AREA] >= 30)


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
    adjacent = any(visible[i] and visible[(i + 1) % 4] for i in range(4))
    plausible = adjacent and _angles_ok(corners, thr)
    if plausible and sum(visible) >= 3:
        plausible = _aspect_ok(corners, thr)
    elif plausible:
        plausible = _two_corner_ok(corners, visible, detection.size, detection, thr)
    fraction, box = (0.0, None)
    if plausible:
        fraction, box = measure_content(corners, detection.ink, detection.size, thr)
    cut = plausible and count_cut_words(detection.ink, detection.region) >= thr.cut_text_words
    content_corners = (tuple((float(x), float(y)) for x, y in box / scale)
                       if box is not None else None)
    return PageCheck(
        ok=bool(plausible and fraction >= thr.content_fraction and not cut),
        corners=as_fractions, visible=visible, inferred=not all(visible),
        content_fraction=float(fraction), content_corners=content_corners, cut_text=bool(cut))


def check_page_png(data):
    """Decode PNG/JPEG bytes once, at reduced size, then check."""
    if not AVAILABLE:
        return NOT_FOUND
    frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_REDUCED_COLOR_2)
    return NOT_FOUND if frame is None else check_page(frame)
```

- [ ] **Step 4: Run to verify pass**

Run: `.\.venv\Scripts\python -m unittest tests.test_page_check -v`
Expected: 11 tests, OK.

Known, accepted behavior: with a *short* text block and two visible corners, the smaller A4 hypothesis fits the text, so the inferred bottom corners can be wrong (up to about 0.28 off) even though the verdict is right. Task 6 should watch for it.

- [ ] **Step 5: Commit**

```bash
git add accessible_ai/page_check.py tests/test_page_check.py
git commit -m "feat: page-framing verdict with content fraction and cut-text guard"
```

---

### Task 5: Benchmark script

**Files:**
- Create: `scripts/page_bench.py`
- Test: `tests/test_page_bench.py`

**Interfaces:**
- Consumes: Task 4's `check_page`.
- Produces: `page_bench.main(argv) -> int` (exit status 1 when any verdict differs from its label); CLI `python scripts/page_bench.py <folder> [--overlay]`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_page_bench.py`:

```python
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from page_synth import a4_quad, render_scene
from scripts import page_bench


class BenchTests(unittest.TestCase):
    def run_bench(self, folder, *extra):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = page_bench.main([str(folder), *extra])
        return status, output.getvalue()

    def make_folder(self, mislabel=False):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        (folder / "good").mkdir()
        (folder / "bad").mkdir()
        page = render_scene(a4_quad((0.5, 0.45)))
        nowhere = render_scene([(-5, -5), (-4, -5), (-4, -4), (-5, -4)], background="clutter")
        cv2.imwrite(str(folder / ("bad" if mislabel else "good") / "page.png"), page)
        cv2.imwrite(str(folder / "bad" / "nothing.png"), nowhere)
        return folder

    def test_matching_labels_exit_zero_and_report_the_confusion_matrix(self):
        status, text = self.run_bench(self.make_folder())
        self.assertEqual(status, 0)
        self.assertIn("2/2 verdicts match their labels", text)
        self.assertNotIn("MISMATCH", text)

    def test_mismatch_is_flagged_and_exit_nonzero(self):
        status, text = self.run_bench(self.make_folder(mislabel=True))
        self.assertEqual(status, 1)
        self.assertIn("MISMATCH", text)

    def test_overlay_images_are_written_on_request(self):
        folder = self.make_folder()
        self.run_bench(folder, "--overlay")
        self.assertTrue((folder / "overlay" / "good_page.jpg").exists())
        self.assertTrue((folder / "overlay" / "bad_nothing.jpg").exists())


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run to verify failure**

Run: `.\.venv\Scripts\python -m unittest tests.test_page_bench -v`
Expected: ERROR, `ImportError: cannot import name 'page_bench' from 'scripts'`.

- [ ] **Step 3: Implement**

Create `scripts/page_bench.py`:

```python
"""Benchmark the page check against labeled photos.

Usage: python scripts/page_bench.py <folder> [--overlay]

<folder> holds `good/` and `bad/` subfolders of photos. Prints one row per photo and a
confusion matrix. With --overlay it writes review images to <folder>/overlay. Keep the
folder outside git (for example .runtime/quality-bench); never copy photos into the repo.
Exit status is 1 when any verdict differs from its label.
"""
import argparse
from pathlib import Path
import sys

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from accessible_ai.page_check import check_page  # noqa: E402

PHOTO_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}


def photos(folder, label):
    return sorted(p for p in (folder / label).glob("*") if p.suffix.lower() in PHOTO_SUFFIXES)


def draw_overlay(frame, result):
    scale = 576 / frame.shape[1]
    image = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    height, width = image.shape[:2]
    to_pixels = np.array([width, height], float)
    if result.corners is not None:
        corners = np.array(result.corners) * to_pixels
        cv2.polylines(image, [corners.astype(np.int32)], True, (0, 255, 0), 3)
        for point, visible in zip(corners, result.visible):
            center = (int(np.clip(point[0], 0, width - 1)), int(np.clip(point[1], 0, height - 1)))
            cv2.circle(image, center, 9, (0, 255, 255) if visible else (0, 0, 255), -1)
    if result.content_corners is not None:
        box = (np.array(result.content_corners) * to_pixels).astype(np.int32)
        cv2.polylines(image, [box], True, (255, 200, 0), 2)
    label = "OK" if result.ok else "RETAKE"
    cv2.putText(image, label, (12, 36), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (255, 255, 255), 3)
    return image


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--overlay", action="store_true")
    args = parser.parse_args(argv)
    counts = {("good", True): 0, ("good", False): 0, ("bad", True): 0, ("bad", False): 0}
    print(f"{'label':5} {'photo':10} {'verdict':7} {'visible':7} {'frac':>5} {'cut':>3}")
    for label in ("good", "bad"):
        for path in photos(args.folder, label):
            frame = cv2.imread(str(path))
            if frame is None:
                print(f"{label:5} {path.stem[:10]:10} unreadable")
                continue
            result = check_page(frame)
            counts[(label, result.ok)] += 1
            visible = "-" if result.visible is None else "".join("V" if v else "." for v in result.visible)
            fraction = "-" if result.content_fraction is None else f"{result.content_fraction:.2f}"
            print(f"{label:5} {path.stem[:10]:10} {'OK' if result.ok else 'RETAKE':7} {visible:7} "
                  f"{fraction:>5} {'yes' if result.cut_text else 'no':>3}"
                  f"{'' if result.ok == (label == 'good') else '   <-- MISMATCH'}")
            if args.overlay:
                out = args.folder / "overlay"
                out.mkdir(exist_ok=True)
                cv2.imwrite(str(out / f"{label}_{path.stem[:8]}.jpg"), draw_overlay(frame, result))
    wrong = counts[("good", False)] + counts[("bad", True)]
    total = sum(counts.values())
    print(f"\n            predicted OK  predicted RETAKE")
    print(f"labeled good {counts[('good', True)]:12} {counts[('good', False)]:16}")
    print(f"labeled bad  {counts[('bad', True)]:12} {counts[('bad', False)]:16}")
    print(f"{total - wrong}/{total} verdicts match their labels")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Run to verify pass**

Run: `.\.venv\Scripts\python -m unittest tests.test_page_bench -v`
Expected: 3 tests, OK.

- [ ] **Step 5: Run it on the real benchmark and confirm the baseline**

Run: `.\.venv\Scripts\python scripts\page_bench.py .runtime\quality-bench --overlay`
Expected: the table and baseline shown in "Status of the starting code" (7/13), and review images in `.runtime\quality-bench\overlay\`.

- [ ] **Step 6: Commit**

```bash
git add scripts/page_bench.py tests/test_page_bench.py
git commit -m "feat: benchmark script for the page check"
```

---

### Task 6: Tune on the real benchmark (hard gate)

**Files:**
- Modify: `accessible_ai/page_detect.py`, `accessible_ai/page_check.py` as the diagnosis requires
- Test: `tests/test_page_detect.py`, `tests/test_page_check.py` (add a regression test for every fixed failure mode that a synthetic scene can reproduce)
- Modify: `docs/superpowers/specs/2026-12-07-page-corner-check-design.md` (record final thresholds and any dropped check)

**Interfaces:**
- Consumes: Tasks 2-5.
- Produces: `THRESHOLDS` and detection constants tuned so `scripts/page_bench.py` prints `13/13 verdicts match their labels`, with all of Tasks 2-5's unit tests still passing.

This task is exploratory by nature, so it has rules instead of fixed code:

1. **Never weaken a synthetic test to make a real photo pass.** The synthetic tests encode the spec. A change that breaks one of them needs a spec amendment first.
2. **Re-run the benchmark after every change** (`scripts\page_bench.py ... --overlay`) and look at the overlays (`.runtime\quality-bench\overlay\`) before trusting the numbers.
3. **Do not overfit.** 13 photos is too few to freeze thresholds. Finish with Step 7.
4. **Labels are fixed** (they are your ground truth): good = `162ef2ea`, `46d63062`, `5f977501`, `97aeb0b5`, `b91ec9f9`, `fef67eee`; bad = `203fc1c7`, `6bc0667b`, `9c72d8d0`, `a14d2e4f`, `adf35de0`, `be1745c1`, `d9db4911`. `6bc0667b` (handwritten card) is expected to fail.

- [ ] **Step 1: Make a debug printer (scratch, do not commit)**

Create it outside the repo, for example `%CLAUDE_JOB_DIR%\tmp\debug_detect.py`, so you can see why a photo returns no page. It prints each hull vertex, whether it counts as on the border, and its interior angle:

```python
import sys
from pathlib import Path
import cv2
sys.path.insert(0, r"C:\Users\nuras\CS_Projects\accessible-ai")
from accessible_ai import page_detect as pd
from accessible_ai.page_geometry import interior_angle

for path in sys.argv[1:]:
    image = pd.to_working_image(cv2.imread(path))
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    height, width = gray.shape
    found = pd.find_page_region(gray, 1.0)
    print(Path(path).stem[:8], "region" if found else "NO REGION")
    if not found:
        continue
    poly = pd._drop_straight_vertices(pd._hull_polygon(found[0]))
    for i, p in enumerate(poly):
        angle = interior_angle(poly[i - 1], p, poly[(i + 1) % len(poly)])
        print("  ", [round(v) for v in p], "border" if pd._on_border(p, width, height) else "inside", round(angle))
```

Run it on the failing good photos: `.\.venv\Scripts\python <path>\debug_detect.py .runtime\quality-bench\good\97aeb0b5*.jpg` (expand the names yourself).

- [ ] **Step 2: Fix "no page found" on good photos**

Failing now: `97aeb0b5`, `b91ec9f9`, `fef67eee` (no detection at all). Diagnose with Step 1's output, in this order, one change at a time:
  - The page edge nearly coincides with the frame border, so a hull vertex lands on the border and breaks the corner chain. `_drop_straight_vertices` (140 degrees) already handles part of this; check whether the vertices for these photos need a lower `STRAIGHT_ANGLE`, or whether a corner within `BORDER_FRACTION` of the border should count as visible when the next vertex is far away.
  - The page region leaks into a hand, finger shadow or bright background (look at the overlay). Candidates: tighten `FLOOD_STEP`, add a saturation limit to the grown region (skin is more saturated than paper), or raise the opening kernel in `find_page_region`.
  - `5f977501` is the dim vignetted photo: it already finds corners but is rejected by the guard (Step 3). Confirm its corners on the overlay.
  
  Add a synthetic regression scene to `tests/test_page_detect.py` for each failure mode you can reproduce (for example a skin-colored blob touching the page, or a page edge within 1 % of the frame border).

- [ ] **Step 3: Fix cut-text false alarms on good photos**

Failing now: `162ef2ea`, `46d63062` and `5f977501` all print `cut=yes` although they are labeled good (and `5f977501` has `VVVV`, content 1.00). The guard counts word-sized ink clusters touching the frame border. Likely causes: ink inside a hand or shadow region, text at the page edge that really is partly cut but labeled acceptable, or double-counting. Options, in order of preference:
  1. Count only ink clusters inside the content box that lie outside the frame in flat coordinates (use `measure_content`'s homography) instead of any cluster touching the border.
  2. Raise `Thresholds.cut_text_words` (try 2, 3) and the minimum cluster area (30).
  3. **Drop the guard** if no setting keeps all six good photos passing while the synthetic "text cut at the side" and "text running off the bottom" tests still fail. Dropping means: set `cut_text` to always `False`, delete the guard's tests and call, and amend the spec (it names this fallback). Content fraction then decides alone.

- [ ] **Step 4: Check the remaining thresholds against the benchmark**

Print the features for all 13 photos (`visible`, `frac`, `cut` from the bench table). Decide each constant from the numbers, not by guessing: `content_fraction` (0.90), `aspect_tolerance` (0.30), `min_visible_edge`, `min_side_edge`, `max_side_divergence`, `seen_gap_mm`, `default_margin_mm`. Change only what a photo forces you to change.

- [ ] **Step 5: Acceptance**

Run: `.\.venv\Scripts\python scripts\page_bench.py .runtime\quality-bench --overlay`
Expected: `13/13 verdicts match their labels`, exit status 0.
Run: `.\.venv\Scripts\python -m unittest discover -s tests -v`
Expected: all page-check tests pass (the server/browser tests that are added later are not required yet).

**If after reasonable effort the benchmark cannot reach 13/13**, stop. Do not lower the bar. Report the remaining mismatches and the overlays, and take the spec's Fallbacks section to the user (text detector first). That decision is theirs.

- [ ] **Step 6: Record the result in the spec**

In the spec, replace the "Open items" tolerance list with the final values, state whether the cut-text guard survived, and note any amended behavior.

- [ ] **Step 7: Ask for more photos before treating thresholds as final**

Tell the user: thresholds were tuned on 13 photos; the spec asks for about 40 labeled photos (more dim and vignetted pages, a white page on a white desk, XIAO camera photos, and pages with only a top edge in view) in `.runtime\quality-bench\good\` and `bad\`. Re-run the benchmark on the larger set; fix what it shows using the same rules. This step can continue in parallel with Tasks 7-9.

- [ ] **Step 8: Commit**

```bash
git add accessible_ai tests docs/superpowers/specs/2026-12-07-page-corner-check-design.md
git commit -m "tune: page check against the labeled benchmark"
```

---

### Task 7: `StagedPhoto` dataclass (pure refactor)

**Files:**
- Modify: `accessible_ai/server.py` (lines 6, 79, 365-395, 432-451, 482)
- Modify: `tests/test_server.py:268,312,318`

**Interfaces:**
- Produces (used by Task 8):

```python
@dataclass
class StagedPhoto:
    capture_id: int
    image: bytes          # normalized PNG
    thumbnail: bytes      # preview JPEG
    owner: object         # the websocket that sent it (XIAO or phone camera)
    page: dict | None = None   # the page_check message once the check finishes (Task 8)
```

`self.staged_photo` is a 4-tuple unpacked by position in six places today. This task changes the type and every use, with no behavior change. The existing test suite is the safety net.

- [ ] **Step 1: Update the tests that index the tuple**

In `tests/test_server.py`, replace the three occurrences of `self.app.staged_photo[0]` (lines 268, 312, 318) with `self.app.staged_photo.capture_id`.

- [ ] **Step 2: Run to verify they fail**

Run: `.\.venv\Scripts\python -m unittest tests.test_server -v`
Expected: the tests that read `staged_photo.capture_id` fail with `AttributeError: 'tuple' object has no attribute 'capture_id'` (`test_new_camera_photo_replaces_pending_photo_without_ai`, `test_camera_can_stage_next_photo_while_previous_answer_generates`).

- [ ] **Step 3: Add the dataclass and convert every use in `server.py`**

3a. Imports: after `from contextlib import suppress` add `from dataclasses import dataclass`.

3b. Define the class directly above `class Application:`:

```python
@dataclass
class StagedPhoto:
    capture_id: int
    image: bytes
    thumbnail: bytes
    owner: object
    page: dict | None = None
```

3c. In `Application.__init__`, replace the comment line:

OLD: `        self.staged_photo = None  # (capture_id, normalized PNG, preview JPEG, owner); never persisted.`
NEW: `        self.staged_photo = None  # StagedPhoto; never persisted.`

3d. `submit_camera` handler. Replace this block:

OLD:
```python
                        staged = self.staged_photo
                        if not staged or message.get("capture_id") != staged[0]:
                            raise ValueError("That camera photo is no longer available. Take another photo.")
                        if not self.state.begin():
                            raise ValueError("Finish or pause typing, or wait for the current request.")
                        request_id = self.state.snapshot()["request_id"]
                        self.active_camera_request = (request_id, staged[3])
                        await self.send_status(staged[3], json.dumps({
                            "type": "camera_submitted", "request_id": request_id,
                        }))
                        self.staged_photo = None
                        self.job = asyncio.create_task(self.generate(
                            staged[1], prompt or self.prompt, self.knowledge.snapshot,
                            normalized=True))
                        await self.broadcast_preview_message({
                            "type": "camera_submitted", "capture_id": staged[0],
                            "request_id": request_id,
                        })
```
NEW:
```python
                        staged = self.staged_photo
                        if not staged or message.get("capture_id") != staged.capture_id:
                            raise ValueError("That camera photo is no longer available. Take another photo.")
                        if not self.state.begin():
                            raise ValueError("Finish or pause typing, or wait for the current request.")
                        request_id = self.state.snapshot()["request_id"]
                        self.active_camera_request = (request_id, staged.owner)
                        await self.send_status(staged.owner, json.dumps({
                            "type": "camera_submitted", "request_id": request_id,
                        }))
                        self.staged_photo = None
                        self.job = asyncio.create_task(self.generate(
                            staged.image, prompt or self.prompt, self.knowledge.snapshot,
                            normalized=True))
                        await self.broadcast_preview_message({
                            "type": "camera_submitted", "capture_id": staged.capture_id,
                            "request_id": request_id,
                        })
```

3e. `discard_camera` handler. Replace:

OLD:
```python
                        staged = self.staged_photo
                        if not staged or message.get("capture_id") != staged[0]:
                            raise ValueError("That camera photo is no longer available.")
                        self.staged_photo = None
                        await self.broadcast_preview_message({
                            "type": "camera_discarded", "capture_id": staged[0],
                        })
                        await self.send_status(staged[3], json.dumps({
```
NEW:
```python
                        staged = self.staged_photo
                        if not staged or message.get("capture_id") != staged.capture_id:
                            raise ValueError("That camera photo is no longer available.")
                        self.staged_photo = None
                        await self.broadcast_preview_message({
                            "type": "camera_discarded", "capture_id": staged.capture_id,
                        })
                        await self.send_status(staged.owner, json.dumps({
```

3f. `stage_camera`, `staged_preview_message`, `status_clients`:

OLD: `        self.staged_photo = (capture_id, image, thumbnail, owner)`
NEW: `        self.staged_photo = StagedPhoto(capture_id, image, thumbnail, owner)`

OLD:
```python
        if replaced and replaced[3] is not owner:
            await self.send_status(replaced[3], json.dumps({
```
NEW:
```python
        if replaced and replaced.owner is not owner:
            await self.send_status(replaced.owner, json.dumps({
```

OLD:
```python
        capture_id, _, thumbnail, _ = self.staged_photo
        return {
            "type": "image_preview", "staged": True, "capture_id": capture_id,
            "request_id": self.state.snapshot()["request_id"] + 1,
            "data": base64.b64encode(thumbnail).decode("ascii"),
        }
```
NEW:
```python
        staged = self.staged_photo
        return {
            "type": "image_preview", "staged": True, "capture_id": staged.capture_id,
            "request_id": self.state.snapshot()["request_id"] + 1,
            "data": base64.b64encode(staged.thumbnail).decode("ascii"),
        }
```

OLD: `        waiting_camera = self.staged_photo[3] if self.staged_photo else None`
NEW: `        waiting_camera = self.staged_photo.owner if self.staged_photo else None`

- [ ] **Step 4: Verify nothing indexes the tuple any more**

Run: `.\.venv\Scripts\python -c "import re; t=open('accessible_ai/server.py').read(); print(re.findall(r'staged\w*\[\d\]|replaced\[\d\]', t))"`
Expected: `[]`.

- [ ] **Step 5: Run the server tests**

Run: `.\.venv\Scripts\python -m unittest tests.test_server -v`
Expected: all pass, including the two that failed in Step 2.

- [ ] **Step 6: Commit**

```bash
git add accessible_ai/server.py tests/test_server.py
git commit -m "refactor: store the staged photo as a StagedPhoto dataclass"
```

---

### Task 8: `page_check` message flow

**Files:**
- Modify: `accessible_ai/server.py` (imports, constants, `Application.__init__`, `stage_camera`, new `run_page_check`, `send_staged_preview`)
- Modify: `accessible_ai/__main__.py:14,57`
- Test: `tests/test_server.py` (new class `PageCheckFlowTests`)

**Interfaces:**
- Consumes: Task 7's `StagedPhoto.page`; Task 4's `PageCheck`, `check_page_png`, `AVAILABLE`.
- Produces: `Application(..., page_checker=None)` (a callable `bytes -> PageCheck`; `None` disables the check, which keeps every existing test unchanged). The viewer receives, after the immediate `image_preview`:

```json
{"type": "page_check", "capture_id": 3, "ok": true,
 "corners": [[x, y], [x, y], [x, y], [x, y]], "visible": [true, true, true, true],
 "inferred": false, "content_fraction": 1.0, "content_corners": [[x, y], ...], "cut_text": false}
```

On failure or timeout: `{"type": "page_check", "capture_id": N, "ok": null, "corners": null}`.

- [ ] **Step 1: Write the failing tests**

In `tests/test_server.py` add `import threading` after `import tempfile`, and `from accessible_ai.page_check import PageCheck` after the `PhotoStore` import. Add this class directly above `class AuthenticatedServerTests`:

```python
class PageCheckFlowTests(unittest.IsolatedAsyncioTestCase):
    RESULT = PageCheck(
        ok=True, corners=((0.1, 0.1), (0.9, 0.1), (0.9, 0.9), (0.1, 0.9)),
        visible=(True, True, True, True), inferred=False, content_fraction=1.0,
        content_corners=None, cut_text=False)

    async def asyncSetUp(self):
        self.gates = []   # one threading.Event per checker call; a missing gate means "no wait"
        self.calls = 0
        self.fail = False
        self.claude = AsyncMock()
        self.claude.generate.return_value = "Image answer"
        self.app = Application(ResponseState(), self.claude, manual_camera_submit=True,
                               page_checker=self.checker)
        self.server = await serve(self.app.connection, "127.0.0.1", 0,
                                  process_request=self.app.http_request)
        self.url = f"ws://127.0.0.1:{self.server.sockets[0].getsockname()[1]}/ws"

    def checker(self, image):
        index = self.calls
        self.calls += 1
        if self.fail:
            raise RuntimeError("boom")
        if index < len(self.gates):
            self.gates[index].wait(5)
        return self.RESULT

    async def asyncTearDown(self):
        for gate in self.gates:
            gate.set()
        await asyncio.gather(*self.app.page_check_tasks, return_exceptions=True)
        self.server.close()
        await self.server.wait_closed()
        if self.app.job:
            await self.app.job

    async def next_of(self, websocket, kind):
        while True:
            message = json.loads(await asyncio.wait_for(websocket.recv(), 3))
            if message["type"] == kind:
                return message

    def photo(self):
        return json.dumps({"type": "image", "data": base64.b64encode(image_bytes()).decode()})

    async def test_preview_is_sent_before_the_check_finishes(self):
        gate = threading.Event()
        self.gates.append(gate)
        async with connect(self.url + "?preview=1") as viewer, connect(self.url) as camera:
            await viewer.recv()
            await viewer.recv()  # camera_state
            await camera.recv()
            await camera.send(self.photo())
            preview = await self.next_of(viewer, "image_preview")
            self.assertTrue(preview["staged"])
            self.assertIsNone(self.app.staged_photo.page)
            gate.set()
            result = await self.next_of(viewer, "page_check")
            self.assertEqual(result["capture_id"], preview["capture_id"])
            self.assertTrue(result["ok"])
            self.assertEqual(len(result["corners"]), 4)
            self.assertEqual(json.loads(json.dumps(self.app.staged_photo.page)), result)

    async def test_reconnecting_viewer_receives_the_stored_result(self):
        async with connect(self.url + "?preview=1") as first, connect(self.url) as camera:
            await first.recv()
            await first.recv()
            await camera.recv()
            await camera.send(self.photo())
            await self.next_of(first, "page_check")
            async with connect(self.url + "?preview=1") as second:
                kinds = [json.loads(await asyncio.wait_for(second.recv(), 3))["type"]
                         for _ in range(4)]
        self.assertEqual(kinds, ["status", "camera_state", "image_preview", "page_check"])

    async def test_late_result_for_a_replaced_photo_is_dropped(self):
        first_gate = threading.Event()
        self.gates.append(first_gate)
        async with connect(self.url + "?preview=1") as viewer, connect(self.url) as camera:
            await viewer.recv()
            await viewer.recv()
            await camera.recv()
            await camera.send(self.photo())
            first = await self.next_of(viewer, "image_preview")
            for _ in range(300):  # wait until the first (blocked) check has started
                if self.calls >= 1:
                    break
                await asyncio.sleep(0.01)
            await camera.send(self.photo())
            second = await self.next_of(viewer, "image_preview")
            self.assertNotEqual(first["capture_id"], second["capture_id"])
            result = await self.next_of(viewer, "page_check")
            self.assertEqual(result["capture_id"], second["capture_id"])
            first_gate.set()
            await asyncio.gather(*self.app.page_check_tasks)
            with self.assertRaises(asyncio.TimeoutError):
                await asyncio.wait_for(self.next_of(viewer, "page_check"), 0.3)

    async def test_failed_check_reports_no_result_and_leaves_staging_intact(self):
        self.fail = True
        async with connect(self.url + "?preview=1") as viewer, connect(self.url) as camera:
            await viewer.recv()
            await viewer.recv()
            await camera.recv()
            with self.assertLogs("accessible_ai.server", level="WARNING") as logs:
                await camera.send(self.photo())
                result = await self.next_of(viewer, "page_check")
            self.assertEqual(logs.output, ["WARNING:accessible_ai.server:Page check failed"])
            self.assertIsNone(result["ok"])
            self.assertIsNone(result["corners"])
            self.assertIsNotNone(self.app.staged_photo)
            await viewer.send(json.dumps({"type": "submit_camera",
                                          "capture_id": result["capture_id"]}))
            accepted = await self.next_of(camera, "camera_submitted")
            self.assertEqual(accepted["request_id"], 1)

    async def test_no_checker_means_no_page_check_message(self):
        self.app.page_checker = None
        async with connect(self.url + "?preview=1") as viewer, connect(self.url) as camera:
            await viewer.recv()
            await viewer.recv()
            await camera.recv()
            await camera.send(self.photo())
            await self.next_of(viewer, "image_preview")
            with self.assertRaises(asyncio.TimeoutError):
                await asyncio.wait_for(self.next_of(viewer, "page_check"), 0.3)
```

- [ ] **Step 2: Run to verify failure**

Run: `.\.venv\Scripts\python -m unittest tests.test_server.PageCheckFlowTests -v`
Expected: ERROR in `asyncSetUp`, `TypeError: Application.__init__() got an unexpected keyword argument 'page_checker'`.

- [ ] **Step 3: Implement in `server.py`**

3a. Imports: change `from dataclasses import dataclass` to `from dataclasses import asdict, dataclass`.

3b. Constant: after `MAX_PIXELS = 25_000_000` add:

```python
PAGE_CHECK_TIMEOUT = 5.0
```

3c. Constructor. OLD:
```python
                 knowledge=None, manual_camera_submit=False, photos=None, whatsapp=None,
                 share_origin=None):
```
NEW:
```python
                 knowledge=None, manual_camera_submit=False, photos=None, whatsapp=None,
                 share_origin=None, page_checker=None):
```
and after `self.capture_id = 0` add:

```python
        self.page_checker = page_checker  # bytes -> PageCheck, or None to disable the check
        self.page_check_tasks = set()
```

3d. At the end of `stage_camera`, after `await self.broadcast_preview_message(self.staged_preview_message())`, add:

```python
        if self.page_checker is not None:
            task = asyncio.create_task(self.run_page_check(capture_id))
            self.page_check_tasks.add(task)
            task.add_done_callback(self.page_check_tasks.discard)
```

3e. New method, directly after `staged_preview_message`:

```python
    async def run_page_check(self, capture_id):
        staged = self.staged_photo
        if staged is None or staged.capture_id != capture_id:
            return
        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(self.page_checker, staged.image), PAGE_CHECK_TIMEOUT)
            message = {"type": "page_check", "capture_id": capture_id, **asdict(result)}
        except Exception:  # includes the timeout; never log image data
            LOGGER.warning("Page check failed")
            message = {"type": "page_check", "capture_id": capture_id,
                       "ok": None, "corners": None}
        current = self.staged_photo
        if current is None or current.capture_id != capture_id:
            return  # replaced, discarded or submitted while the check ran
        current.page = message
        await self.broadcast_preview_message(message)
```

3f. `send_staged_preview`. OLD:
```python
    async def send_staged_preview(self, websocket):
        await self.send_status(websocket, json.dumps(self.staged_preview_message()))
```
NEW:
```python
    async def send_staged_preview(self, websocket):
        await self.send_status(websocket, json.dumps(self.staged_preview_message()))
        if self.staged_photo.page is not None:
            await self.send_status(websocket, json.dumps(self.staged_photo.page))
```

- [ ] **Step 4: Wire the real checker in `__main__.py`**

Add after `from .knowledge import KnowledgeBase`:

```python
from .page_check import AVAILABLE as PAGE_CHECK_AVAILABLE, check_page_png
```

and in `run()`, in the `Application(...)` call, after `share_origin=options.public_url,` add:

```python
                      page_checker=check_page_png if PAGE_CHECK_AVAILABLE else None,
```

- [ ] **Step 5: Run the new tests and the whole server suite**

Run: `.\.venv\Scripts\python -m unittest tests.test_server -v`
Expected: all pass, including the five new tests (the existing tests build `Application` without a checker, so they see no `page_check` messages).

- [ ] **Step 6: Commit**

```bash
git add accessible_ai/server.py accessible_ai/__main__.py tests/test_server.py
git commit -m "feat: send a page_check message after the staged preview"
```

---

### Task 9: Browser overlay, verdict text, E2E and docs

**Files:**
- Modify: `accessible_ai/web/index.html` (CSS after line 34; markup line 129; script: before `function setBackend`, in the `camera_state`, `camera_discarded` and `image_preview` branches, new `page_check` branch)
- Modify: `tests/e2e_browser.py`
- Modify: `README.md`, `AGENTS.md`

**Interfaces:**
- Consumes: Task 8's `page_check` message (shape above).
- Produces: `#page-verdict` (an `aria-live` paragraph with exactly `Photo OK` or `Retake photo`), `#page-overlay` (an SVG sized and positioned over the drawn, letterboxed image area) containing `.page-quad`, `.page-content`, `.corner` (and `.corner.inferred` plus `.arrow` for off-frame corners).

- [ ] **Step 1: Write the failing browser tests**

In `tests/e2e_browser.py`, after `from PIL import Image` add `import cv2`. After the `from websockets.sync.client import connect` line add:

```python

sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_synth import a4_quad, render_scene  # noqa: E402
```

Add these methods to `BrowserTests`, after `test_wearable_photo_appears_on_open_page`:

```python
    def send_scene(self, scene):
        png = cv2.imencode(".png", scene)[1].tobytes()
        parsed = urlsplit(self.base_url)
        camera = connect(f"ws://{parsed.netloc}/ws?{parsed.query}")
        self.addCleanup(camera.close)
        camera.recv(timeout=3)
        camera.send(json.dumps({
            "type": "image", "data": base64.b64encode(png).decode("ascii"), "prompt": "",
        }))

    def test_page_check_outlines_the_page_on_the_drawn_image_area(self):
        self.open_app()
        self.send_scene(render_scene(a4_quad((0.5, 0.45))))
        expect(self.page.locator("#page-verdict")).to_have_text("Photo OK")
        expect(self.page.locator("#page-overlay")).to_be_visible()
        expect(self.page.locator("#page-overlay .page-quad")).to_have_count(1)
        expect(self.page.locator("#page-overlay .corner")).to_have_count(4)
        geometry = self.page.evaluate("""() => {
            const image = document.querySelector('#capture-preview');
            const box = image.getBoundingClientRect();
            const overlay = document.querySelector('#page-overlay').getBoundingClientRect();
            return {box: [box.left, box.top, box.right, box.bottom],
                    overlay: [overlay.left, overlay.top, overlay.right, overlay.bottom],
                    natural: [image.naturalWidth, image.naturalHeight]};
        }""")
        left, top, right, bottom = geometry["overlay"]
        box = geometry["box"]
        self.assertGreaterEqual(left, box[0] - 1)
        self.assertGreaterEqual(top, box[1] - 1)
        self.assertLessEqual(right, box[2] + 1)
        self.assertLessEqual(bottom, box[3] + 1)
        # object-fit: contain letterboxes this tall photo, so the overlay must be narrower
        # than the element and have the photo's own aspect ratio.
        self.assertLess(right - left, (box[2] - box[0]) - 10)
        natural_w, natural_h = geometry["natural"]
        self.assertAlmostEqual((right - left) / (bottom - top), natural_w / natural_h, delta=0.01)
        expect(self.page.locator("#camera-submit")).to_be_enabled()  # warn, never block

    def test_page_check_asks_for_a_retake_without_blocking_submit(self):
        self.open_app()
        self.send_scene(render_scene([(-5, -5), (-4, -5), (-4, -4), (-5, -4)],
                                     background="clutter"))
        expect(self.page.locator("#page-verdict")).to_have_text("Retake photo")
        expect(self.page.locator("#page-overlay")).to_be_hidden()
        expect(self.page.locator("#camera-submit")).to_be_enabled()
```

- [ ] **Step 2: Run to verify failure**

Run: `.\.venv\Scripts\python tests\e2e_browser.py BrowserTests.test_page_check_outlines_the_page_on_the_drawn_image_area BrowserTests.test_page_check_asks_for_a_retake_without_blocking_submit`
Expected: both fail with a Playwright timeout waiting for `#page-verdict` (element not found).

- [ ] **Step 3: Add the markup and CSS**

3a. Replace the capture image line (129):

OLD: `    <img id="capture-preview" alt="Most recent photo received while this page was open" hidden>`
NEW:
```html
    <div class="capture-stage">
      <img id="capture-preview" alt="Most recent photo received while this page was open" hidden>
      <svg id="page-overlay" aria-hidden="true" hidden></svg>
    </div>
    <p id="page-verdict" class="small" aria-live="polite"></p>
```

3b. After the `#preview, #capture-preview { ... }` CSS rule (line 34) add:

```css
    .capture-stage { position: relative; }
    #page-overlay { position: absolute; pointer-events: none; overflow: visible; }
    #page-overlay[hidden] { display: none; }
    #page-overlay .page-quad { fill: rgba(118, 213, 188, 0.12); stroke: #76d5bc; stroke-width: 3; }
    #page-overlay .page-content { fill: none; stroke: #ffd166; stroke-width: 2; stroke-dasharray: 6 5; }
    #page-overlay .corner { fill: #76d5bc; stroke: #0c1719; stroke-width: 2; }
    #page-overlay .corner.inferred { fill: none; stroke: #ff8a8a; stroke-width: 3; stroke-dasharray: 3 3; }
    #page-overlay .arrow { stroke: #ff8a8a; stroke-width: 3; }
```

(Visible and inferred corners differ by shape and dashing, not only by colour.)

- [ ] **Step 4: Add the script**

Insert this block immediately before the line `  function setBackend(mode) {`:

```javascript
  let pageCheck = null;
  const SVG_NS = 'http://www.w3.org/2000/svg';
  function svgElement(name, attributes) {
    const node = document.createElementNS(SVG_NS, name);
    for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
    return node;
  }
  // The photo is letterboxed (object-fit: contain), so the overlay must cover the drawn image
  // rectangle, not the <img> element.
  function drawnImageRect(image) {
    const boxWidth = image.clientWidth, boxHeight = image.clientHeight;
    const naturalWidth = image.naturalWidth, naturalHeight = image.naturalHeight;
    if (!naturalWidth || !naturalHeight || !boxWidth || !boxHeight) return null;
    const scale = Math.min(boxWidth / naturalWidth, boxHeight / naturalHeight);
    const width = naturalWidth * scale, height = naturalHeight * scale;
    return {left: image.offsetLeft + (boxWidth - width) / 2,
            top: image.offsetTop + (boxHeight - height) / 2, width, height};
  }
  function clearPageCheck() {
    pageCheck = null;
    element('page-overlay').setAttribute('hidden', '');
    element('page-overlay').replaceChildren();
    element('page-verdict').textContent = '';
  }
  function renderPageCheck() {
    const overlay = element('page-overlay');
    if (!pageCheck || pageCheck.ok === null || pageCheck.ok === undefined) {
      overlay.setAttribute('hidden', '');
      element('page-verdict').textContent = '';
      return;
    }
    element('page-verdict').textContent = pageCheck.ok ? 'Photo OK' : 'Retake photo';
    const rect = pageCheck.corners ? drawnImageRect(element('capture-preview')) : null;
    if (!rect) { overlay.setAttribute('hidden', ''); return; }
    overlay.style.left = `${rect.left}px`;
    overlay.style.top = `${rect.top}px`;
    overlay.style.width = `${rect.width}px`;
    overlay.style.height = `${rect.height}px`;
    overlay.setAttribute('viewBox', `0 0 ${rect.width} ${rect.height}`);
    const toPoint = ([x, y]) => [x * rect.width, y * rect.height];
    const joined = points => points.map(point => point.join(',')).join(' ');
    const quad = pageCheck.corners.map(toPoint);
    const children = [svgElement('polygon', {class: 'page-quad', points: joined(quad)})];
    if (pageCheck.content_corners) {
      children.push(svgElement('polygon', {
        class: 'page-content', points: joined(pageCheck.content_corners.map(toPoint)),
      }));
    }
    quad.forEach(([x, y], index) => {
      const visible = Boolean(pageCheck.visible && pageCheck.visible[index]);
      const cx = Math.min(Math.max(x, 0), rect.width);
      const cy = Math.min(Math.max(y, 0), rect.height);
      children.push(svgElement('circle', {
        class: visible ? 'corner' : 'corner inferred', cx, cy, r: 8,
      }));
      if (!visible) {  // off-frame corner: clamp to the edge and point toward it
        const dx = x - cx, dy = y - cy, length = Math.hypot(dx, dy) || 1;
        children.push(svgElement('line', {
          class: 'arrow', x1: cx, y1: cy, x2: cx + dx / length * 16, y2: cy + dy / length * 16,
        }));
      }
    });
    overlay.replaceChildren(...children);
    overlay.removeAttribute('hidden');
  }
  element('capture-preview').addEventListener('load', renderPageCheck);
  addEventListener('resize', renderPageCheck);
```

- [ ] **Step 5: Handle the messages**

5a. New branch: insert immediately before `      if (message.type === 'image_preview') {`:

```javascript
      if (message.type === 'page_check') {
        if (message.capture_id !== stagedCaptureId) return;
        pageCheck = message;
        renderPageCheck();
        return;
      }
```

5b. In the `image_preview` branch, after `        if (!message.staged && stagedCaptureId !== null) return;` add:

```javascript
        clearPageCheck();
```

5c. In the `camera_state` branch, OLD:
```javascript
        if (!message.staged && stagedCaptureId !== null) {
          stagedCaptureId = null;
          element('capture-preview').hidden = true;
```
NEW:
```javascript
        if (!message.staged && stagedCaptureId !== null) {
          stagedCaptureId = null;
          clearPageCheck();
          element('capture-preview').hidden = true;
```

5d. In the `camera_discarded` branch, after the line `          cameraSubmitting = false;` (the one directly followed by `element('capture-preview').hidden = true;`), add `          clearPageCheck();`.

- [ ] **Step 6: Run the browser tests**

Run: `.\.venv\Scripts\python tests\e2e_browser.py`
Expected: the two new tests pass and the existing browser tests still pass (they send a tiny 96 px image, which gets a "no page" result and an empty verdict).

- [ ] **Step 7: Update the docs**

7a. `README.md`: after the paragraph that begins "Turn the switch off to use the existing staged-photo flow", add:

```markdown
### Page check

When a camera photo is staged, the app checks whether the A4 page is well enough in frame and shows **Photo OK** or **Retake photo** under the preview, with the detected page outline, corners and text area drawn on the photo (dashed corners are inferred from the A4 shape because they are outside the frame). The check is advisory: **Submit photo** always works. It uses OpenCV and runs on this PC. To compare it with your own labeled photos, put them in `.runtime/quality-bench/good/` and `bad/` and run `.\.venv\Scripts\python scripts\page_bench.py .runtime\quality-bench --overlay`.
```

7b. `AGENTS.md`, in the "Code map" list add:

```markdown
- `accessible_ai/page_check.py`, `page_detect.py`, `page_geometry.py`: page-framing check for staged photos (OpenCV). `server.py` sends its result as a `page_check` message after the preview; the phone page draws it as an overlay. Advisory only; never blocks submission. Benchmark with `scripts/page_bench.py` on labeled photos kept in git-ignored `.runtime/quality-bench/`.
```

and in "Development workflow" step 3 add: "Run `python tests/e2e_browser.py` also after page-check overlay changes."

- [ ] **Step 8: Final verification**

Run: `.\.venv\Scripts\python -m unittest discover -s tests -v`
Expected: everything passes (the native Windows and live-provider tests are not part of `discover`).
Run: `node --test deploy/worker.test.mjs`
Expected: pass (untouched).
Run: `.\.venv\Scripts\python scripts\page_bench.py .runtime\quality-bench`
Expected: the Task 6 result (13/13).
Run the app in demo mode and look at it once by eye: `.\run.cmd --demo --no-desktop`, send a photo from the phone page or the wearable path, and confirm the overlay, the verdict text, and that **Submit photo** still works.

- [ ] **Step 9: Commit**

```bash
git add accessible_ai/web/index.html tests/e2e_browser.py README.md AGENTS.md
git commit -m "feat: show the page check overlay and verdict on the staged photo"
```

---

## Self-review against the spec

- **Pass rule (gate, plausibility, content fraction, cut-text guard):** Tasks 3-4 build it and test it on synthetic scenes; Task 6 validates it against the real benchmark (expected verdict table).
- **Content box rules (seen text end, 10 mm gap, 20 mm default margin, opposite margin):** `_axis_extent` in Task 4, tested by "text ends inside frame passes / runs off fails".
- **Corner order (clockwise from nearest top-left):** Task 2 `order_corners` tests; Task 4 order test; rotated/landscape scenes in Task 3.
- **Contract (`PageCheck`, `check_page`, `check_page_png`, one decode, `AVAILABLE`):** Task 4, including the OpenCV-missing and JSON tests.
- **`StagedPhoto` and stored result:** Tasks 7-8. The spec says `page: PageCheck | None`; the implementation stores the broadcast message dict instead (it is what a reconnecting window needs). Update the spec wording when committing this plan.
- **Preview not delayed, `capture_id` race check, reconnect, failure path, no logging of content:** Task 8 tests.
- **Overlay, letterboxing, aria-live, exact verdict text, warn-never-block:** Task 9 (letterbox geometry is asserted in the E2E test).
- **Content box dashed outside the frame:** simplified. The content box is drawn dashed over the frame with `overflow: visible`, so a part outside the frame shows beyond the photo edge only where the page layout allows; off-frame corners get arrows. If that is not good enough visually, adjust in Task 9 Step 4.
- **Dependencies, `run.cmd` repair for existing venvs, README, AGENTS.md:** Tasks 1 and 9. `setup-cloud-fallback.cmd` and `manu.cmd` contain no install step (checked); `debug-camera.cmd` installs separately and is unchanged.
- **Benchmark script and 40-photo requirement:** Tasks 5 and 6 (Step 7).
- **Out of scope respected:** no firmware, no blur check, no live-feed build.
- **Known gap to watch:** the prototype's real-photo accuracy (7/13). Task 6 is the gate.
