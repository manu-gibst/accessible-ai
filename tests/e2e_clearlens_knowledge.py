"""Browser check for Knowledge Pack uploads on the ClearLens Settings page.

Run with python tests/e2e_clearlens_knowledge.py; requires Playwright and a browser.
Uses --demo, so no model requests are made.
"""

import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.parse import quote

from playwright.sync_api import sync_playwright, expect

token = os.environ.get("ACCESSIBLE_AI_TOKEN", "")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from test_knowledge import pack_for, slide_pdf  # noqa: E402


def wait_for_port(port, process):
    for _ in range(150):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return
        except OSError:
            if process.poll() is not None:
                raise RuntimeError("Demo application exited during startup")
            time.sleep(0.1)
    raise RuntimeError("Demo application did not start")


def main():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        raw = slide_pdf()
        with_pack = root / "COMP"
        with_pack.mkdir()
        (with_pack / "l4.pdf").write_bytes(raw)
        (with_pack / "knowledge-pack.json").write_bytes(pack_for(raw, "l4.pdf"))
        without_pack = root / "BARE"
        without_pack.mkdir()
        (without_pack / "l4.pdf").write_bytes(raw)

        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        process = subprocess.Popen(
            [sys.executable, "-m", "accessible_ai", "--demo", "--no-desktop",
             "--host", "127.0.0.1", "--port", str(port),
             "--knowledge-file", str(root / "knowledge.json"),
             "--photo-dir", str(root / "photos")],
            cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=0x08000000 if sys.platform == "win32" else 0,
        )
        try:
            wait_for_port(port, process)
            with sync_playwright() as playwright:
                browser = None
                for channel in ("msedge", "chrome", None):
                    try:
                        options = {"channel": channel} if channel else {}
                        browser = playwright.chromium.launch(headless=True, timeout=12000, **options)
                        break
                    except Exception:
                        continue
                if browser is None:
                    raise RuntimeError("No headless browser available")
                try:
                    page = browser.new_page(viewport={"width": 1200, "height": 900})
                    page.on("dialog", lambda dialog: dialog.accept())
                    page.goto(f"http://127.0.0.1:{port}/" + (f"?token={quote(token)}" if token else ""))
                    page.get_by_role("button", name="Open settings").click()
                    link = page.get_by_role("link", name="download the skill")
                    expect(link).to_have_attribute("href", "/downloads/build-knowledge-pack.zip")
                    expect(page.get_by_text("Each upload replaces the whole Knowledge Base.")).to_be_visible()
                    folder = page.locator('input[type="file"][webkitdirectory]')
                    expect(page.get_by_text("0 files")).to_be_visible(timeout=15000)

                    folder.set_input_files(str(with_pack))
                    expect(page.get_by_text("2 slides")).to_be_visible(timeout=60000)

                    folder.set_input_files(str(without_pack))
                    expect(page.get_by_role("alert").filter(
                        has_text="looks like lecture slides but has no records")).to_be_visible(timeout=30000)
                    print("ClearLens Settings: skill link shown, pack upload shows 2 slides, "
                          "slides without a pack are refused; no model requests.")
                finally:
                    browser.close()
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


if __name__ == "__main__":
    main()
