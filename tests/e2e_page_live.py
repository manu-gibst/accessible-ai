"""Live page outline in the ClearLens camera screen. Run with python tests/e2e_page_live.py;
requires Playwright and a browser. Uses the demo app (no model usage)."""

import base64
import json
from pathlib import Path
import sys
import threading
import unittest
from urllib.parse import urlsplit

import cv2
import numpy as np
from playwright.sync_api import expect
from websockets.sync.client import connect

sys.path.insert(0, str(Path(__file__).resolve().parent))
import e2e_browser  # noqa: E402  (a module, so unittest does not collect its tests)
from page_synth import a4_quad, render_scene  # noqa: E402

FRAME_SIZE = (640, 480)


def jpeg_frame(scene):
    return base64.b64encode(cv2.imencode(".jpg", scene, [cv2.IMWRITE_JPEG_QUALITY, 70])[1]).decode()


class LiveOutlineBrowserTests(e2e_browser.BrowserTests):
    """Reuses the demo-app and browser setup of BrowserTests; none of its tests are re-run."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.app_url = cls.base_url.replace("/classic", "/", 1)

    def open_camera_screen(self, source=None):
        if source:
            self.context.add_init_script(
                f"localStorage.setItem('accessible-ai-camera-source', '{source}')")
        self.page.goto(self.app_url)
        expect(self.page.get_by_role("region", name="Camera preview")).to_be_visible()

    def start_fake_camera(self, scene):
        """A phone-camera stand-in that streams the same frame about five times a second."""
        parsed = urlsplit(self.base_url)
        camera = connect(f"ws://{parsed.netloc}/ws?{parsed.query}")
        camera.recv(timeout=3)  # status
        camera.send(json.dumps({"type": "camera_register", "source": "phone"}))
        camera.recv(timeout=3)  # stream_control
        frame = {"data": jpeg_frame(scene)}
        stop = threading.Event()

        def stream():
            while not stop.is_set():
                try:
                    camera.send(json.dumps({"type": "stream_frame", "data": frame["data"]}))
                except Exception:
                    return
                stop.wait(0.2)

        thread = threading.Thread(target=stream, daemon=True)
        thread.start()

        def close():
            stop.set()
            thread.join(2)
            camera.close()

        self.addCleanup(close)
        return frame

    def test_green_outline_follows_a_page_and_disappears_without_one(self):
        page_scene = render_scene(a4_quad((0.5, 0.5), width=0.30, size=FRAME_SIZE),
                                  size=FRAME_SIZE, lines=22)
        frame = self.start_fake_camera(page_scene)
        self.open_camera_screen()
        outline = self.page.get_by_test_id("page-outline")
        expect(outline).to_be_visible()
        expect(self.page.get_by_role("status").filter(has_text="Page detected")).to_have_count(1)
        # The outline sits on the drawn page: inside the preview box, centred like the page.
        geometry = self.page.evaluate("""() => {
            const svg = document.querySelector('[data-testid="page-outline"]');
            const box = svg.parentElement.getBoundingClientRect();
            const points = svg.querySelectorAll('polygon')[1].getAttribute('points')
                .split(' ').map(pair => pair.split(',').map(Number));
            return {width: box.width, height: box.height, points};
        }""")
        self.assertEqual(len(geometry["points"]), 4)
        for x, y in geometry["points"]:
            self.assertTrue(0 <= x <= geometry["width"] and 0 <= y <= geometry["height"], (x, y))
        cx = sum(x for x, _ in geometry["points"]) / 4 / geometry["width"]
        cy = sum(y for _, y in geometry["points"]) / 4 / geometry["height"]
        self.assertAlmostEqual(cx, 0.5, delta=0.08)
        self.assertAlmostEqual(cy, 0.5, delta=0.08)
        # Taking a picture is never blocked or changed by the indicator.
        expect(self.page.get_by_role("button", name="Open settings")).to_be_enabled()
        # Now the camera sees no page: nothing is drawn and the chip disappears.
        frame["data"] = jpeg_frame(render_scene(
            [(-5, -5), (-4, -5), (-4, -4), (-5, -4)], size=FRAME_SIZE, background="clutter"))
        expect(outline).to_have_count(0)
        expect(self.page.get_by_text("Page detected", exact=True)).to_have_count(0)

    def test_a_page_with_a_corner_out_of_frame_gets_no_outline(self):
        cut = render_scene(a4_quad((0.5, 0.78), width=0.30, size=FRAME_SIZE),
                           size=FRAME_SIZE, lines=12)
        self.start_fake_camera(cut)
        self.open_camera_screen()
        expect(self.page.get_by_role("img", name="Live camera view")).to_be_visible()
        self.page.wait_for_timeout(1500)
        expect(self.page.get_by_test_id("page-outline")).to_have_count(0)
        expect(self.page.get_by_text("Page detected", exact=True)).to_have_count(0)

    def test_device_camera_sends_small_probe_frames(self):
        sent = []

        def on_socket(socket):
            socket.on("framesent", lambda payload: sent.append(payload))

        self.page.on("websocket", on_socket)
        self.open_camera_screen("device-camera")
        expect(self.page.get_by_label("Live view from this device camera")).to_be_attached()
        for _ in range(60):  # the page's CSP forbids wait_for_function, so poll
            if self.page.evaluate("document.querySelector('video')?.videoWidth > 0"):
                break
            self.page.wait_for_timeout(100)
        self.page.wait_for_timeout(1600)
        probes = []
        for payload in sent:
            text = payload if isinstance(payload, str) else payload.decode("utf-8", "replace")
            if '"page_probe"' in text:
                probes.append(json.loads(text))
        self.assertGreaterEqual(len(probes), 1)
        raw = base64.b64decode(probes[0]["data"])
        image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
        self.assertIsNotNone(image)
        self.assertLessEqual(image.shape[1], 640)
        self.assertLessEqual(image.shape[0], 480)
        # The fake device camera shows no paper, so there is no outline.
        expect(self.page.get_by_test_id("page-outline")).to_have_count(0)


# e2e_browser.BrowserTests' own tests are inherited; do not run them a second time.
for _name in dir(e2e_browser.BrowserTests):
    if _name.startswith("test_"):
        setattr(LiveOutlineBrowserTests, _name, None)


if __name__ == "__main__":
    unittest.main(verbosity=2)
