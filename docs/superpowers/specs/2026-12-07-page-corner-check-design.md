# Page-corner photo check — design

Status: draft v3 (revised after review; content-fraction validator and live-feed design merged from the notes file). Date: 2026-12-07.

## Goal

Tell the user, shortly after a photo is staged, whether the photographed A4 paper page is well enough in frame for the AI to read it, and show *how the page was detected* (outline, corners and content area) directly on the photo in the browser window. Later, show the outline on the live camera feed.

This spec covers **page framing only**. Text crispness / blur is a separate later spec.

## Decisions already made

- **Warn, never block.** The result is advisory. **Submit photo** stays enabled whatever the verdict.
- **Pass/fail only.** The verdict text is exactly "Photo OK" or "Retake photo", with no reason text. The drawn overlay is the explanation.
- **Script first, no ML model.** OpenCV and numpy only. A text-detection or document-corner model is a fallback, added only if the ~40-photo benchmark proves it is needed (see Fallbacks).
- **Corner-based labels.** Benchmark labels were sorted by corners; blur is ignored at this stage.
- **Reviewable detection.** Outline and corners are drawn on the staged preview in the browser window.

## Pass rule

A photo **passes** when all of these hold:

1. **Page found** (see the pipeline).
2. **Gate: at least two adjacent corners are visible**, i.e. one complete page edge is in view. A corner is *visible* if it lies inside the frame with a margin of about 1 % of the frame size; otherwise it is *inferred*. With one visible corner or none, the page cannot be mapped reliably, so the check fails rather than guesses.
3. **The page fit is plausible** (below).
4. **Content fraction ≥ 0.90.** The share of the page's *content box* that lies inside the frame, measured in millimetres on the flattened A4 page (below).
5. **No cut-text guard hit.** Text must not run off the frame along a stretch of the frame border inside the content box (below; amended after the benchmark).

The 0.90 threshold, the margins and the guard tolerance are set from the benchmark. This replaces the earlier "two corners plus text body inside frame" formulation; the gate in 2 stays because the flat-page mapping needs it.

### Plausibility checks (check 3)

- **Four corners available** (visible, or out of view where two page edges seen in the frame meet when continued past the frame border; at least two adjacent ones visible): require an aspect ratio near 1 : 1.414 (either orientation) and every interior angle between about 55° and 125°. *Amended after the benchmark:* originally "three visible plus one by line intersection"; `fef67eee` shows two visible top corners while both bottom corners are out of view but the bottom edge crosses the frame, so the bottom corners are measured, not guessed.
- **Exactly two adjacent corners visible and the far pair not measurable** (the far pair is placed by the A4 prior): the page height is not measured, so the A4 aspect check cannot run. Instead require all of:
  - the visible edge is at least 25 % of the frame's matching dimension;
  - both side edges leaving the two corners exist as fitted lines of at least 15 % of the frame's matching dimension, and lie on the boundary of the detected page region (not on stray bright edges);
  - the interior angles at the two visible corners are within 55°-125°;
  - the two side edges do not cross inside the frame and converge or diverge by less than about 35° (plausible perspective).
- **One visible corner, or none:** fail (the gate).

### Content box and content fraction (checks 4 and 5)

All geometry is in the page's own millimetres, not image pixels, because in pixels the near part of a tilted page looks larger than the far part and skews the fraction.

1. **Flatten.** `cv2.getPerspectiveTransform` maps the four corners (inferred ones included) to a flat 210 × 297 mm A4 page. For two visible corners, the inferred pair lies along the side edges at the A4 height for the observed edge length (weak-perspective approximation).
2. **Build the content box** on the flat page from the ink mask (warp the frame flat with `cv2.warpPerspective`), per side:
   - **Side whose text start/end is seen:** use the measured text extent. For a side the frame cuts off, the text end counts as *seen* when blank paper of at least about 10 mm separates the last ink from the frame border. `b91ec9f9` relies on this: the page runs off the bottom of the frame but the text ends before it, so its content box ends inside the frame and the photo passes.
   - **Side where ink reaches the frame border:** the text end cannot be seen. Use the margin measured on the opposite side if that side is visible, otherwise a default margin of about 20 mm. The box always contains all the ink that is seen, even where it reaches past that assumed margin.
   - Ink within about 12 px (working size) of the page outline, including its out-of-view part, is not text: where a page edge leaves the frame or runs along the frame border, the dark sliver between edge and border looks like ink. It is ignored for the content box and the guard.
3. **Content fraction.** Map the frame rectangle onto the flat page with the inverse transform, intersect it with the content box using `cv2.intersectConvexConvex`:
   `content_fraction = area(content box ∩ frame) / area(content box)`.
4. **Cut-text guard (amended after the benchmark).** Only the frame border next to the content box counts. The guard fires when text ink touches at least 6 % of the length of one frame side there: a text line chopped lengthwise (text running off the top or bottom of a portrait page) or a column of chopped line starts. This fails the photo even when the fraction is ≥ 0.90. The original rule ("any word-sized ink cluster touching the border") fired on five of the six good photos. Most hits were the dark sliver where a page edge leaves the frame; the rest were one or two real line *ends* touching a side border (`5f977501`, `fef67eee`, `162ef2ea`: at most 3 % of the side). A few line ends at a side border are therefore left to the content fraction.

### Corner order

Corners are returned **clockwise starting from the corner nearest the frame's top-left**. The order is defined relative to the frame, not the page, so an upside-down, sideways or landscape page needs no special handling. `visible` uses the same order.

### Expected benchmark verdicts

| Photo | Visible corners | Verdict |
|---|---|---|
| `b91ec9f9` | 2 (top pair); bottom pair inferred, text ends in frame | pass |
| `46d63062`, `162ef2ea`, `fef67eee`, `5f977501` | 2-3 measured by the detector; the others out of view where seen edges meet | pass |
| `97aeb0b5` | 1 (top-left); bottom-left out of view where seen edges meet; right pair off frame | labeled pass, **fails the gate**: see below |
| `9c72d8d0`, `be1745c1` | 1 | fail (gate) |
| `6bc0667b` | handwritten card, no reliable page | fail (accepted) |
| `203fc1c7`, `a14d2e4f`, `adf35de0`, `d9db4911` | no paper | fail |

**Benchmark result after tuning (Task 6): 12/13.** The one mismatch is `97aeb0b5`. It and `be1745c1` (labeled bad) show the same page from nearly the same position: one visible corner (top-left), the left edge leaving the frame halfway down, the bottom edge crossing the frame, the right side off frame. `be1745c1` is the sharper of the two and has *less* text cut (its right-most word is whole; in `97aeb0b5` it is cut). No framing rule that is monotonic in how much of the page or text is in view can pass `97aeb0b5` and fail `be1745c1`, so one of the two labels needs a second look (or the label reflects something other than framing, for example blur, which is out of scope here). Both fail the two-adjacent-visible-corners gate today. Letting one visible corner plus one measured out-of-view neighbour pass the gate does not help: both then fail the content fraction (0.66 and 0.64).

## Module contract

New `accessible_ai/page_check.py`:

```python
@dataclass(frozen=True)
class PageCheck:
    ok: bool
    corners: tuple[tuple[float, float], ...] | None          # 4 (x, y) fractions of the frame; order above; may lie outside [0, 1]
    visible: tuple[bool, bool, bool, bool] | None
    inferred: bool                                           # any corner came from the A4 prior or line extension
    content_fraction: float | None                           # 0..1, share of the content box in frame
    content_corners: tuple[tuple[float, float], ...] | None  # content box mapped back onto the photo, frame fractions
    cut_text: bool                                           # the cut-text guard fired

def check_page(frame: numpy.ndarray) -> PageCheck: ...        # BGR or grayscale uint8; core, any size
def check_page_png(data: bytes) -> PageCheck: ...             # decodes once with OpenCV, reduced size, then check_page
```

- **Input type:** `stage_camera` already holds the normalized image as PNG bytes. `server.py` calls `check_page_png(image)`, which decodes once at reduced resolution (`IMREAD_REDUCED_*`): no second full decode, no PIL round trip. `check_page` takes a numpy array so the live-feed path can decode a small JPEG once and call it directly.
- **Pure:** no I/O, no logging of pixels, no persistence. Returns `ok=False, corners=None` when no page is found.
- **Size-independent:** coordinates are fractions of the frame, so one result draws on the full image, the preview thumbnail or a live-feed frame. Internally works at about 576 px wide (frames already smaller are not upscaled). Budget: under 100 ms on a normalized photo; tens of milliseconds on a 640×480 live frame.
- **Optional dependency behaviour:** if `cv2` fails to import, the check is disabled: the app starts, staging works, and no overlay or verdict is shown. It never crashes the server.

## Detection pipeline

1. **Downscale** to about 576 px wide.
2. **Find the text body.** Mark ink as pixels darker than their local median background; dilate and keep the largest dense blob. This anchors "page" to printed content and keeps lamps, monitors and walls out of it.
3. **Sample paper tone** from non-ink pixels inside the body.
4. **Grow the page region** outward from the body over pixels whose tone is close to the local paper tone with low saturation. Follow slow brightness falloff (vignette, uneven light) but stop at sharp steps. This is the planned fix for `5f977501`, where the far end of the page is darker than a single global tone allows. Clean with morphological close/open. As built: flood fill with a small per-pixel step from seeds spread over the paper between the text lines; Canny edges act as walls, so the region cannot creep around a page edge into a wall or ceiling of nearly the paper's tone; pixels with HSV saturation above 60 are excluded (skin, wood), and a body whose paper is that saturated is not a page; after the opening, the page corners it rounded off are restored from the unopened region; a region whose tone spread (interquartile range / median) exceeds 0.25 spans several surfaces and is rejected.
5. **Fit the edges.** Convex hull of the region boundary; hull edges lying along one side of the frame border are not page edges; each page edge is refitted as a straight line to the region outline along it (ends and the frame border excluded). Not built: snapping to the strongest nearby brightness step.
6. **Corners** are intersections of consecutive page edges: at their shared vertex when both are in view, or out of view where an edge leaving the frame and the next edge entering it meet (only if they meet beyond the frame-border points, within one frame size, at 50-130°). With two or three corners in a row and the rest not measurable, the remaining corners come from the A4 prior (two corners) or a parallelogram (three). Visible vs. outside is decided afterwards.
7. **Gate and plausibility checks**, then **flatten, content box, content fraction, cut-text guard**, then the verdict.

State of the prototype (throwaway scripts, not in the repo): steps 1-3 and a global-tone version of steps 4-5 find a plausible four-edge page on about 6 of 9 paper photos. Known failures: the dim vignetted photo (needs the adaptive growth), outlines inset from the real edge (needs snapping), and a bright monitor next to the page. Steps 6-7 are not yet built.

### Fallbacks (only if the benchmark requires them)

The whole measure depends on the edge fit. If fewer than two page edges are found, the check fails instead of guessing. If the ~40-photo benchmark shows edge-finding is too fragile on dim or white-on-white photos, upgrade in this order:

1. A small **text detector** (OpenCV `cv2.dnn.TextDetectionModel_DB` with a PaddleOCR detection ONNX model, a few MB) to find the content box directly; text boxes touching the frame border show cut-off content without needing the page edges.
2. A **document-corner model** (DocAligner-style ONNX via `onnxruntime`), only if page-edge finding keeps failing.

Each adds a model file to ship and license, so each needs its own approval.

## Server integration (staged photo)

### Stored staged photo

`self.staged_photo` today is a 4-tuple unpacked by position (`staged[0]`, `staged[1]`, `staged[3]`, and a destructure in `staged_preview_message`). It becomes a small mutable dataclass:

```python
@dataclass
class StagedPhoto:
    capture_id: int
    image: bytes          # normalized PNG
    thumbnail: bytes      # preview JPEG
    owner: object         # the websocket that sent it (XIAO or phone camera)
    page: dict | None = None   # the `page_check` message, filled in when the check finishes
```

All existing positional uses are converted to attributes. Never persisted, as before.

### Message flow (preview is not delayed)

1. `stage_camera` builds the thumbnail and broadcasts the `image_preview` message **immediately**, as today. The check is not on this path.
2. It then starts the check in a worker thread (`asyncio.to_thread(check_page_png, image)`).
3. When it completes, if `capture_id` still equals `self.capture_id` and the staged photo is still that capture, it stores the result in `staged.page` and broadcasts a separate **`page_check`** message to `preview_clients`: `{type: "page_check", capture_id, ok, corners, visible, inferred, content_fraction, content_corners, cut_text}`. If the capture was replaced or discarded meanwhile, the result is dropped, using the same race check `stage_camera` already uses.
4. `send_staged_preview` (browser window connects or reconnects) sends `image_preview` and then, if `staged.page` is set, the `page_check` message. A reconnecting window gets the overlay without a recheck.
5. An exception or timeout sends `page_check` with `ok: null, corners: null`, shown as "no result" (no overlay, no verdict). Staging and **Submit photo** are unaffected.

## Browser page

- `web/index.html`: an SVG overlay with `viewBox="0 0 1 1"` over the staged photo drawing the page quadrilateral, four corner markers and the content box. Visible corners are solid; inferred corners are dashed and, if off-frame, clamped to the frame edge with an arrow so they stay on screen. The part of the content box outside the frame is drawn dashed so the user sees what is cut off.
- **Letterboxing is a requirement.** `#capture-preview` uses `object-fit: contain` and `max-height: 320px` (`index.html:34`), so the image is drawn smaller than its element. The overlay is positioned and sized from the drawn image rectangle (computed from the element box and `naturalWidth`/`naturalHeight`) and recomputed on load and on resize. The same applies to `#stream-image`.
- The verdict is text in an `aria-live` region: **"Photo OK"** or **"Retake photo"**. Colour is never the only signal.
- Staged photos only, in this spec.

## Later: live camera feed (not built here)

Yes, the corners can be drawn over the live feed. Corners are frame fractions, so the same SVG overlay works over `#stream-image` at any size.

- **Where it runs.** Live frames pass through `server.py` unchanged today (`stream_frame`, capped at **640×480**, validated at line 241). Add a throttled check: at most 2-3 per second, run with `asyncio.to_thread`, skip a frame if a check is still running, so the feed does not stutter.
- **Staying on the right frame.** Send each result in the same message as its frame: `{"type":"stream_frame","data":…,"page":{…}}`. Unchecked frames keep the last outline, which fades after about 0.5 s so a stale outline never lingers.
- **Accuracy.** At 640×480 page edges are still clear but text is only blobs, so the live overlay is **framing guidance only**. The staged full-resolution photo always gets the final verdict. Live frames' corners are never reused for the staged photo.
- **Sensor crop.** OV2640/OV3660 sensors can crop differently at different resolutions, so the live view may not match the photo. Check the difference once on the XIAO. If it differs, make the live threshold slightly stricter than 0.90.
- **Rejected alternative:** running OpenCV.js in the browser (no network delay, but about an 8 MB download, a second implementation to keep in sync, and slower on phones). Revisit only if server-side lag is noticeable.

## Dependencies and setup

- Add `numpy` and `opencv-python-headless` to `pyproject.toml` runtime dependencies. No model weights.
- **`run.cmd` only installs when `accessible-ai` is not yet installed** (`pip show accessible-ai`), so existing virtual environments would never receive the new dependencies. `run.cmd` must also check for `opencv-python-headless` and run `pip install -e .` when it is missing. The README's manual setup (`pip install -e .`) already works; `setup-cloud-fallback.cmd` and `manu.cmd` should be checked for similar installs.
- README gets a short note about the page check and its dependency.

## Out of scope

- **XIAO / phone-camera "retake" feedback.** The XIAO is the staged photo's owner and is deliberately excluded from status updates while a photo is staged; its firmware (`camera_wifi_client.ino`) only acts on `stream_control`, `error`, `camera_submitted` and `status`. A retake buzz needs a new message sent to the owner, a firmware handler and a re-flash, and the owner may be the phone camera instead. Deferred to a follow-up spec; until then the verdict reaches browser windows only.
- Text crispness / blur detection (a later spec; simple sharpness statistics did not separate the benchmark, OCR confidence is the likely next candidate).
- Handwritten pages, non-A4 paper, stacks of several pages.
- Blocking submission, spoken reasons, directional guidance ("move left").
- Building the live-feed check (the design above is for the follow-up).

## Testing

- **Unit tests** (`tests/test_page_check.py`): synthetic A4 pages rendered by the test, warped by random homographies, over plain, lamp and wall backgrounds, with 0-4 corners pushed out of frame, and a no-page set (clutter, screens). Assertions on `ok`, visible-corner count, corner order, corner position error and `content_fraction` against the known ground truth. Includes rotated, upside-down and landscape pages for the corner-order rule; a two-corner case with the text running off the frame (must fail) versus ending before it (must pass); and a chopped-line case for the cut-text guard.
- **Server tests** (`tests/test_server.py`, next to the existing `image_preview` assertions around lines 153 and 299): staging sends `image_preview` first and `page_check` after; a reconnecting viewer gets both; a replaced capture drops a late result; a check that raises still leaves staging and submit working.
- **Browser E2E** (`tests/e2e_browser.py`, `--demo`, no model usage): overlay and verdict text appear for a staged demo photo and sit on the drawn image area under `object-fit: contain`.
- **Benchmark script** `scripts/page_bench.py <folder>`: runs a folder with `good/` and `bad/`, prints a per-photo table (visible corners, `content_fraction`, `cut_text`, verdict) and a confusion matrix, and writes overlay images for review. Success target on the current 13 photos: every verdict matches its label. Thresholds tuned on 13 images will overfit, so the plan requires roughly 40 labeled photos (more dim and vignetted pages, white-on-white, XIAO camera photos) before thresholds are treated as final.

## Privacy and safety

Consistent with `AGENTS.md`: no image bytes or detection output in logs beyond the boolean verdict; nothing persisted; no real user photos in repo fixtures. Benchmark photos live in git-ignored `.runtime/quality-bench/` only. The check runs in the local Windows app, so the hosted proxy needs no change.

## Open items for the plan

- **Tolerances after Task 6** (set on 13 photos, so provisional until the ~40-photo benchmark): content fraction ≥ 0.90 (good photos measure 0.93-1.00); default margin 20 mm; blank-paper distance for a seen text end 10 mm; visible-corner margin 1.2 % of the frame width (min 3 px); A4 aspect tolerance ±30 %; corner angles 55-125°; two-corner checks: visible edge ≥ 25 % and side edges ≥ 15 % of the smaller frame dimension, side divergence ≤ 35°; cut-text guard: text on ≥ 6 % of one frame side's length; text clearance from the page outline 12 px; paper saturation ≤ 60 (HSV, 0-255); paper tone spread ≤ 0.25; Canny walls 20/50; hull simplification 0.5 % of the perimeter. Unchanged from the plan except the guard, which was redefined (it did not survive unchanged: see the content box section), and the detection constants that are new.
- **Label conflict:** `97aeb0b5` (good) versus `be1745c1` (bad), see the benchmark result above. Needs the user's decision before the bar of "every verdict matches its label" can be met.
- Whether the live-feed threshold differs from the staged-photo threshold (depends on the XIAO crop check).
