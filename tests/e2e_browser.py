"""Run with python tests/e2e_browser.py; requires Playwright and a browser."""

from io import BytesIO
import base64
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.parse import quote, urlsplit

import cv2
from PIL import Image
from playwright.sync_api import sync_playwright, expect
from websockets.sync.client import connect

sys.path.insert(0, str(Path(__file__).resolve().parent))
from page_synth import a4_quad, render_scene  # noqa: E402


ROOT = Path(__file__).resolve().parents[1]
DEMO_RESPONSE = "This is a demo response. Each keypress types the next character."


def register_phone(camera):
    """Read the status, register as the phone camera, and return the stream_control reply."""
    camera.recv(timeout=3)  # status
    camera.send(json.dumps({"type": "camera_register", "source": "phone"}))
    return json.loads(camera.recv(timeout=3))


class BrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.resources = []
        cls.addClassCleanup(cls.cleanup_resources)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        cls.knowledge_temp = tempfile.TemporaryDirectory()
        cls.resources.append(cls.knowledge_temp.cleanup)
        cls.photos_temp = tempfile.TemporaryDirectory()
        cls.resources.append(cls.photos_temp.cleanup)
        cls.log = tempfile.TemporaryFile(mode="w+b")
        cls.resources.append(cls.log.close)
        cls.process = subprocess.Popen(
            [sys.executable, "-m", "accessible_ai", "--demo", "--no-desktop",
             "--host", "127.0.0.1", "--port", str(port),
             "--knowledge-file", str(Path(cls.knowledge_temp.name) / "knowledge.json"),
             "--photo-dir", cls.photos_temp.name],
            cwd=ROOT, stdout=cls.log, stderr=subprocess.STDOUT,
            creationflags=0x08000000 if sys.platform == "win32" else 0,
        )
        cls.resources.append(cls.stop_app)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            cls.log.seek(0)
            output = cls.log.read().decode("utf-8", errors="replace")
            ready_url = f"http://127.0.0.1:{port}/"
            if cls.process.poll() is not None:
                raise RuntimeError("Demo application exited during startup")
            if ready_url in output:
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                        break
                except OSError:
                    pass
            time.sleep(0.05)
        else:
            raise RuntimeError("Demo application did not start within 15 seconds")
        token = os.environ.get("ACCESSIBLE_AI_TOKEN", "")
        cls.base_url = f"http://127.0.0.1:{port}/classic" + (
            f"?token={quote(token)}" if token else ""
        )
        cls.playwright = sync_playwright().start()
        cls.resources.append(cls.playwright.stop)
        failures = []
        for channel in ("msedge", "chrome", None):
            try:
                options = {"channel": channel} if channel else {}
                options["args"] = ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"]
                cls.browser = cls.playwright.chromium.launch(headless=True, timeout=12000, **options)
                cls.resources.append(cls.browser.close)
                print(f"Browser: {channel or 'cached Chromium'} {cls.browser.version}", flush=True)
                break
            except Exception as error:
                failures.append(str(error).splitlines()[0])
        else:
            raise RuntimeError("No headless browser available: " + "; ".join(failures))
        output_image = BytesIO()
        Image.new("RGB", (96, 64), "#268977").save(output_image, "PNG")
        cls.image = {"name": "synthetic.png", "mimeType": "image/png", "buffer": output_image.getvalue()}

    @classmethod
    def stop_app(cls):
        if cls.process.poll() is None:
            cls.process.terminate()
            try:
                cls.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                cls.process.kill()
                cls.process.wait(timeout=5)

    @classmethod
    def cleanup_resources(cls):
        for cleanup in reversed(cls.resources):
            cleanup()

    def setUp(self):
        self.context = self.browser.new_context(
            viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True,
        )
        self.addCleanup(self.context.close)
        self.page = self.context.new_page()
        self.page.set_default_timeout(6000)
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))

    def tearDown(self):
        self.assertEqual(self.errors, [], "Uncaught browser JavaScript errors")

    def open_app(self):
        self.page.goto(self.base_url)
        expect(self.page.locator("#connection")).to_have_text("Connected")
        self.assertEqual(self.page.url, self.base_url)

    def upload(self, selector):
        self.page.locator(selector).set_input_files(self.image)
        expect(self.page.locator("#preview")).to_be_visible()
        self.page.wait_for_function("document.querySelector('#preview').naturalWidth === 96")
        expect(self.page.locator("#filename")).to_contain_text("synthetic.png")
        expect(self.page.locator("#send")).to_be_enabled()
        self.page.locator("#prompt").fill("Read the synthetic image; demo must not call a provider.")
        self.page.locator("#send").click()
        expect(self.page.locator("#response")).to_have_text(DEMO_RESPONSE)
        expect(self.page.locator("#status")).to_contain_text("Select a textbox")
        expect(self.page.locator("#count")).to_have_text(f"0 / {len(DEMO_RESPONSE)} characters typed")
        expect(self.page.locator("#progress")).to_have_attribute("value", "0")
        expect(self.page.locator("#send")).to_be_enabled()

    def test_camera_and_file_upload_preview_and_response(self):
        self.open_app()
        expect(self.page.locator("#camera")).to_have_attribute("capture", "environment")
        self.upload("#camera")
        self.upload("#file")

    def test_camera_capture_mode_gallery_and_saved_choice(self):
        self.open_app()
        self.page.locator("#settings-toggle").click()
        self.page.locator("#capture-mode-toggle").check()
        expect(self.page.locator("#capture-screen")).to_be_visible()
        parsed = urlsplit(self.base_url)
        with connect(f"ws://{parsed.netloc}/ws?{parsed.query}") as camera:
            self.assertEqual(register_phone(camera),
                             {"type": "stream_control", "enabled": True})
            encoded = base64.b64encode(self.image["buffer"]).decode("ascii")
            jpeg = BytesIO()
            Image.new("RGB", (96, 64), "#268977").save(jpeg, "JPEG")
            camera.send(json.dumps({"type": "stream_frame",
                                    "data": base64.b64encode(jpeg.getvalue()).decode("ascii")}))
            self.page.wait_for_function("() => document.querySelector('#stream-image').naturalWidth === 96")
            camera.send(json.dumps({"type": "capture_photo", "data": encoded}))
            expect(self.page.locator("#photos-open")).to_have_text("1 photo")
            self.page.locator("#photos-open").click()
            expect(self.page.locator("#gallery-grid .photo-card")).to_have_count(1)
            self.page.locator("#gallery-grid .photo-card > button").click()
            expect(self.page.locator("#photo-modal")).to_be_visible()
            self.page.wait_for_function("() => document.querySelector('#modal-image').naturalWidth === 96")
            self.page.locator("#modal-like").click()
            expect(self.page.locator("#modal-state")).to_contain_text("AI done")
            expect(self.page.locator("#modal-answer")).to_have_text(DEMO_RESPONSE)
            stored = json.loads((Path(self.photos_temp.name) / "index.json").read_text(encoding="utf-8"))
            share_token = stored[-1]["share_token"]
            share_page = self.page.context.new_page()
            self.addCleanup(share_page.close)
            share_page.goto(f"http://{parsed.netloc}/share/{share_token}")
            expect(share_page.locator("#answer")).to_have_text(DEMO_RESPONSE)
            expect(share_page.locator("#answer")).to_have_attribute("data-rendered", "true")
            expect(share_page.locator("img[alt='Shared photo']")).to_have_js_property("naturalWidth", 96)
            share_page.locator("#answer").evaluate("""element => {
              element.textContent = '## Shared proof\\n\\n**Bold** and $x^2$';
              window.renderAnswerInto(element, element.textContent, element.textContent);
            }""")
            expect(share_page.locator("#answer h2")).to_have_text("Shared proof")
            expect(share_page.locator("#answer strong")).to_have_text("Bold")
            self.assertGreater(share_page.locator("#answer .katex").count(), 0)
            self.page.locator("#modal-close").click()
            expect(self.page.locator("#gallery-grid .photo-card p")).to_contain_text("Finished")
            self.page.reload()
            expect(self.page.locator("#capture-screen")).to_be_visible()
            expect(self.page.locator("#photos-open")).to_have_text("1 photo")
            self.page.locator("#photos-open").click()
            self.page.locator("#gallery-grid .photo-card > button").click()
            expect(self.page.locator("#modal-answer")).to_have_text(DEMO_RESPONSE)
            self.page.locator("#modal-remove").click()
            expect(self.page.locator("#photos-open")).to_have_text("0 photos")

    def test_second_phone_camera_stream_and_remote_capture(self):
        self.open_app()
        self.page.locator("#settings-toggle").click()
        self.page.locator("#capture-mode-toggle").check()
        expect(self.page.locator("#remote-capture")).to_be_disabled()
        camera_context = self.browser.new_context(permissions=["camera"])
        self.addCleanup(camera_context.close)
        camera_context.add_init_script("""(() => {
          navigator.mediaDevices.getUserMedia = async () => {
            const canvas = document.createElement('canvas');
            canvas.width = 1280; canvas.height = 720;
            const context = canvas.getContext('2d');
            const draw = () => { context.fillStyle = '#268977'; context.fillRect(0, 0, 1280, 720); };
            draw(); setInterval(draw, 100);
            return canvas.captureStream(10);
          };
        })();""")
        camera_page = camera_context.new_page()
        camera_page.goto(self.page.locator("#phone-camera-link").get_attribute("href"))
        expect(camera_page.locator("#connection")).to_have_text("Connected")
        expect(camera_page.locator("#capture")).to_be_enabled()
        expect(self.page.locator("#remote-capture")).to_be_enabled()
        self.page.wait_for_function("() => document.querySelector('#stream-image').naturalWidth === 240")
        expect(self.page.locator("#stream-image")).to_have_js_property("naturalHeight", 135)
        camera_page.locator("#lock-touch").click()
        expect(camera_page.locator("#touch-shield")).to_be_visible()
        self.page.locator("#remote-capture").click()
        expect(self.page.locator("#photos-open")).to_have_text("1 photo")
        self.page.locator("#photos-open").click()
        self.page.locator("#gallery-grid .photo-card > button").click()
        self.page.wait_for_function("() => document.querySelector('#modal-image').naturalWidth === 1280")
        expect(self.page.locator("#modal-image")).to_have_js_property("naturalHeight", 720)
        camera_page.locator("#unlock-hold").hover()
        camera_page.mouse.down()
        expect(camera_page.locator("#touch-shield")).to_be_hidden(timeout=4000)
        camera_page.mouse.up()
        camera_page.close()
        expect(self.page.locator("#remote-capture")).to_be_disabled()

    def test_formatted_answer_renders_math_and_sanitizes_html(self):
        self.open_app()
        self.page.evaluate("""() => window.renderAnswer(
          '## Proof\\n\\n1. **Base case:** $2^2=4>3$.\\n\\n' +
          '$$2^{k+1}>k+2$$\\n\\n<img src=x onerror=alert(1)>',
          'Proof\\n1. Base case: 2^2=4>3.')""")
        expect(self.page.locator("#response h2")).to_have_text("Proof")
        expect(self.page.locator("#response ol li")).to_contain_text("Base case")
        self.assertGreaterEqual(self.page.locator("#response .katex").count(), 2)
        self.assertEqual(self.page.locator("#response img").count(), 0)

    def test_upload_from_phone_appears_on_open_page(self):
        self.open_app()
        expect(self.page.locator("#camera-submit")).to_be_disabled()
        parsed = urlsplit(self.base_url)
        with connect(f"ws://{parsed.netloc}/ws?{parsed.query}") as camera:
            register_phone(camera)
            camera.send(json.dumps({
                "type": "image",
                "data": base64.b64encode(self.image["buffer"]).decode("ascii"),
                "prompt": "",
            }))
            expect(self.page.locator("#capture-preview")).to_be_visible()
            expect(self.page.locator("#capture-full")).to_be_visible()
            self.assertTrue(self.page.locator("#capture-full").get_attribute("href").startswith("blob:"))
            self.page.wait_for_function("document.querySelector('#capture-preview').naturalWidth === 96")
            expect(self.page.locator("#capture-caption")).to_contain_text("Camera photo ready")
            expect(self.page.locator("#camera-submit")).to_be_enabled()
            self.page.locator("#camera-submit").click()
            expect(self.page.locator("#response")).to_have_text(DEMO_RESPONSE)
            expect(self.page.locator("#camera-submit")).to_be_disabled()
            self.assertEqual(self.page.locator("#token").count(), 0)

    def send_scene(self, scene):
        png = cv2.imencode(".png", scene)[1].tobytes()
        parsed = urlsplit(self.base_url)
        camera = connect(f"ws://{parsed.netloc}/ws?{parsed.query}")
        self.addCleanup(camera.close)
        register_phone(camera)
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

    def test_staged_camera_photo_survives_page_open(self):
        parsed = urlsplit(self.base_url)
        with connect(f"ws://{parsed.netloc}/ws?{parsed.query}") as camera:
            register_phone(camera)
            camera.send(json.dumps({
                "type": "image", "data": base64.b64encode(self.image["buffer"]).decode("ascii"),
                "prompt": "",
            }))
            self.open_app()
            expect(self.page.locator("#capture-preview")).to_be_visible()
            expect(self.page.locator("#camera-submit")).to_be_enabled()
            self.page.locator("#camera-submit").click()
            expect(self.page.locator("#response")).to_have_text(DEMO_RESPONSE)

    def test_second_phone_photo_replaces_pending_photo(self):
        self.open_app()
        parsed = urlsplit(self.base_url)
        replacement = BytesIO()
        Image.new("RGB", (48, 32), "#b34128").save(replacement, "PNG")
        with connect(f"ws://{parsed.netloc}/ws?{parsed.query}") as camera:
            register_phone(camera)
            for content, expected_width in ((self.image["buffer"], 96),
                                            (replacement.getvalue(), 48)):
                camera.send(json.dumps({
                    "type": "image", "data": base64.b64encode(content).decode("ascii"),
                }))
                self.page.wait_for_function(
                    "width => document.querySelector('#capture-preview').naturalWidth === width",
                    arg=expected_width,
                )
            expect(self.page.locator("#camera-submit")).to_be_enabled()
            self.page.locator("#camera-submit").click()
            expect(self.page.locator("#response")).to_have_text(DEMO_RESPONSE)

    def test_discarded_camera_photo_can_be_retaken(self):
        self.open_app()
        parsed = urlsplit(self.base_url)
        photo = json.dumps({
            "type": "image", "data": base64.b64encode(self.image["buffer"]).decode("ascii"),
        })
        with connect(f"ws://{parsed.netloc}/ws?{parsed.query}") as camera:
            register_phone(camera)
            camera.send(photo)
            expect(self.page.locator("#camera-discard")).to_be_enabled()
            self.page.locator("#camera-discard").click()
            expect(self.page.locator("#camera-submit")).to_be_disabled()
            self.assertEqual(json.loads(camera.recv(timeout=3))["type"], "error")
            camera.send(photo)
            expect(self.page.locator("#camera-submit")).to_be_enabled()
            self.page.locator("#camera-submit").click()
            expect(self.page.locator("#response")).to_have_text(DEMO_RESPONSE)

    def test_settings_upload_persists_and_clear_removes_documents(self):
        self.open_app()
        self.page.locator("#settings-toggle").click()
        expect(self.page.locator("#knowledge-settings")).to_be_visible()
        expect(self.page.locator("#knowledge-message")).to_have_text("No documents loaded.")
        self.page.locator("#knowledge-files").set_input_files({
            "name": "lesson.md", "mimeType": "text/markdown", "buffer": b"The answer is 42.",
        })
        self.page.locator("#knowledge-upload").click()
        expect(self.page.locator("#knowledge-list")).to_contain_text("lesson.md")
        self.page.reload()
        self.page.locator("#settings-toggle").click()
        expect(self.page.locator("#knowledge-list")).to_contain_text("lesson.md")
        self.page.locator("#knowledge-clear").click()
        expect(self.page.locator("#knowledge-message")).to_have_text("No documents loaded.")

    def test_settings_uploads_more_than_twenty_files_over_eight_megabytes(self):
        self.open_app()
        self.page.locator("#settings-toggle").click()
        self.assertNotIn("20 files", self.page.locator("#knowledge-selection").inner_text())
        documents = [
            {"name": f"note-{index}.txt", "mimeType": "text/plain",
             "buffer": b" " * (410 * 1024) + f"Useful note {index}".encode()}
            for index in range(21)
        ]
        self.page.locator("#knowledge-files").set_input_files(documents)
        self.page.locator("#knowledge-upload").click()
        expect(self.page.locator("#knowledge-list li")).to_have_count(21, timeout=45000)
        expect(self.page.locator("#knowledge-error")).to_be_hidden()
        self.page.locator("#knowledge-clear").click()
        expect(self.page.locator("#knowledge-message")).to_have_text("No documents loaded.")

    def test_connects_without_pairing(self):
        self.open_app()
        self.assertEqual(self.page.evaluate(
            "getComputedStyle(document.documentElement).colorScheme"), "dark")
        self.assertEqual(self.page.locator("#token").count(), 0)
        expect(self.page.locator("#send")).to_be_disabled()
        expect(self.page.locator("#error")).to_be_hidden()
        self.page.goto(self.base_url + "#token=obsolete")
        expect(self.page.locator("#connection")).to_have_text("Connected")
        self.assertEqual(self.page.url, self.base_url)

    def test_reload_and_socket_reconnect_preserve_response(self):
        self.open_app()
        self.upload("#file")
        self.page.reload()
        expect(self.page.locator("#connection")).to_have_text("Connected")
        expect(self.page.locator("#response")).to_have_text(DEMO_RESPONSE)
        self.page.evaluate("socket.close()")
        expect(self.page.locator("#connection")).to_have_text("Disconnected")
        expect(self.page.locator("#send")).to_be_disabled()
        expect(self.page.locator("#connection")).to_have_text("Connected")
        expect(self.page.locator("#response")).to_have_text(DEMO_RESPONSE)
        self.upload("#camera")

    def test_malformed_messages_and_damaged_image_allow_retry(self):
        self.open_app()
        for message, expected in (("[]", "Expected an image"),
                                  ('{"type":"image","data":"%%%"}', "base64")):
            self.page.evaluate("message => socket.send(message)", message)
            expect(self.page.locator("#error")).to_contain_text(re.compile(expected, re.IGNORECASE))
            expect(self.page.locator("#connection")).to_have_text("Connected")
        self.page.locator("#file").set_input_files(
            {"name": "damaged.png", "mimeType": "image/png", "buffer": b"not an image"},
        )
        self.page.locator("#send").click()
        expect(self.page.locator("#status")).to_contain_text("Unsupported or damaged image")
        expect(self.page.locator("#send")).to_be_enabled()
        self.upload("#file")
        expect(self.page.locator("#error")).to_be_hidden()

    def test_oversized_file_rejected_and_mobile_layout(self):
        self.open_app()
        self.page.locator("#file").set_input_files(
            {"name": "oversized.png", "mimeType": "image/png", "buffer": b"x" * (10 * 1024 * 1024 + 1)},
        )
        expect(self.page.locator("#error")).to_contain_text("exceeds 10 MB")
        expect(self.page.locator("#send")).to_be_disabled()
        for width in (320, 390, 768):
            self.page.set_viewport_size({"width": width, "height": 844})
            self.assertTrue(self.page.evaluate(
                "document.documentElement.scrollWidth <= window.innerWidth"), f"Overflow at {width}px")
        self.upload("#file")


if __name__ == "__main__":
    unittest.main(verbosity=2)
