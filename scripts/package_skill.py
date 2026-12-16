"""Zip the /_build-knowledge-pack skill for the website's download link.

Run after editing skills/_build-knowledge-pack/, then rebuild web-ui so the zip reaches
accessible_ai/web/downloads/.
"""

from io import BytesIO
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "_build-knowledge-pack"
ZIP_PATH = ROOT / "web-ui" / "public" / "downloads" / "build-knowledge-pack.zip"


def build_zip():
    """Same bytes on every platform: plain-string sort order, fixed metadata, no compression."""
    output = BytesIO()
    with ZipFile(output, "w", ZIP_STORED) as archive:
        for file in sorted(SKILL.iterdir(), key=lambda item: item.name):
            info = ZipInfo(f"{SKILL.name}/{file.name}", date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_STORED
            info.create_system = 3
            info.external_attr = 0o644 << 16
            archive.writestr(info, file.read_bytes().replace(b"\r\n", b"\n"))
    return output.getvalue()


if __name__ == "__main__":
    ZIP_PATH.parent.mkdir(parents=True, exist_ok=True)
    ZIP_PATH.write_bytes(build_zip())
    print(f"Wrote {ZIP_PATH.relative_to(ROOT)}")
