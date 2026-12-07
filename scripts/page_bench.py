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
    if total == 0:
        print("no readable photos found")
        return 1
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
