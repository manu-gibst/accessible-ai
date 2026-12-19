"""Run with python tests/e2e_followup.py; demo server, no model usage.

A finished photo chat accepts a follow-up question, shows it and its answer, and the
conversation survives a reload.
"""

from io import BytesIO
import base64
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest

from PIL import Image
from urllib.parse import quote

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
DEMO = "This is a demo response"

SEND_PHOTO = """async ([data, token]) => await new Promise((resolve, reject) => {
  const socket = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws?preview=1&token=' + encodeURIComponent(token));
  socket.onopen = () => socket.send(JSON.stringify({type: 'capture_photo', data}));
  socket.onmessage = (event) => {
    const message = JSON.parse(event.data);
    if (message.type === 'gallery_captured') {
      socket.send(JSON.stringify({type: 'gallery_like', id: message.id}));
      setTimeout(() => { socket.close(); resolve(message.id); }, 600);
    }
  };
  setTimeout(() => reject(new Error('no capture')), 5000);
})"""


class FollowUpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        cls.data = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.data.cleanup)
        cls.log = tempfile.TemporaryFile()
        cls.addClassCleanup(cls.log.close)
        cls.process = subprocess.Popen(
            [sys.executable, "-m", "accessible_ai", "--demo", "--no-desktop", "--host", "127.0.0.1",
             "--port", str(port), "--photo-dir", str(Path(cls.data.name) / "photos"),
             "--knowledge-file", str(Path(cls.data.name) / "knowledge.json")],
            cwd=ROOT, stdout=cls.log, stderr=subprocess.STDOUT)
        cls.addClassCleanup(cls.process.terminate)
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.3).close()
                break
            except OSError:
                time.sleep(0.1)
        cls.token = os.environ.get("ACCESSIBLE_AI_TOKEN", "")
        cls.url = f"http://127.0.0.1:{port}/" + (f"?token={quote(cls.token)}" if cls.token else "")
        cls.playwright = sync_playwright().start()
        cls.addClassCleanup(cls.playwright.stop)
        for channel in ("msedge", "chrome", None):
            try:
                cls.browser = cls.playwright.chromium.launch(
                    headless=True, **({"channel": channel} if channel else {}))
                cls.addClassCleanup(cls.browser.close)
                break
            except Exception:
                continue
        else:
            raise RuntimeError("No headless browser available")

    def open_chat(self, page):
        page.get_by_role("button", name="Chats", exact=False).first.click()
        page.get_by_role("list", name="AI chat history").get_by_role("button").first.click()

    def test_follow_up_question_gets_an_answer_and_survives_reload(self):
        page = self.browser.new_page(viewport={"width": 1100, "height": 900})
        self.addCleanup(page.close)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.set_default_timeout(8000)
        page.goto(self.url)
        image = BytesIO()
        Image.new("RGB", (96, 64), "#268977").save(image, "PNG")
        page.evaluate(SEND_PHOTO, [base64.b64encode(image.getvalue()).decode(), self.token])
        page.reload()
        self.open_chat(page)
        box = page.get_by_label("Ask a follow-up question")
        expect(box).to_be_enabled()
        self.assertEqual(page.get_by_text("Unimplemented").count(), 0)
        box.fill("Why is that the answer?")
        page.get_by_role("button", name="Send follow-up question").click()
        thread = page.get_by_role("log", name="Conversation messages")
        expect(thread.get_by_text("Why is that the answer?")).to_be_visible()
        expect(thread.get_by_text(DEMO)).to_have_count(2)
        expect(box).to_have_value("")
        page.reload()
        self.open_chat(page)
        expect(page.get_by_role("log", name="Conversation messages")
               .get_by_text("Why is that the answer?")).to_be_visible()
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
