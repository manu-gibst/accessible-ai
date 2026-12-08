"""Synthetic A4 page scenes for tests. No real photos."""
import cv2
import numpy as np

PX_PER_MM = 3


def flat_page(seed=0, lines=38, margin_mm=20, paper=(238, 238, 238)):
    rng = np.random.default_rng(seed)
    w, h = 210 * PX_PER_MM, 297 * PX_PER_MM
    page = np.full((h, w, 3), paper, np.uint8)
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
                 seed=0, lines=38, rotate=0, paper=(238, 238, 238)):
    """corners: 4 (x, y) frame fractions for the flat page's TL, TR, BR, BL.
    rotate: number of 90-degree turns applied to the flat page first.
    background: plain, lamp, screen, clutter, or wall (a bright wall of almost the
    paper's tone above the frame's middle).
    paper: BGR colour of the sheet."""
    w, h = size
    page = np.rot90(flat_page(seed, lines, paper=paper), rotate).copy()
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
    elif background == "wall":
        bg[: h // 2] = 226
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
