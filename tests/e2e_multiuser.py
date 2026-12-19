"""Run with python tests/e2e_multiuser.py; two people on one hosted demo server (no model usage)."""

from io import BytesIO
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.parse import urlsplit

from PIL import Image
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
DEMO_TEXT = "This is a demo response"
SCREENSHOTS = ROOT / ".runtime" / "screens"
SCREENSHOTS.mkdir(parents=True, exist_ok=True)  # git-ignored; for looking at the layout
CAMERA_ARGS = ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"]


KEY_JS = "(new URLSearchParams(location.search).get('key') ? '&key=' + encodeURIComponent(new URLSearchParams(location.search).get('key')) : '')"

WS_ASK = """async ({message}) => await new Promise((resolve) => {
  const socket = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws?preview=1' + """ + KEY_JS + """);
  const types = []; let photos = -1;
  const done = () => { try { socket.close(); } catch (e) {} resolve({types, photos}); };
  socket.onopen = () => socket.send(JSON.stringify(message));
  socket.onmessage = (event) => {
    const data = JSON.parse(event.data);
    if (data.type === 'gallery_list') photos = data.photos.length;
    if (data.type === 'gallery_photo' || data.type === 'error') types.push(data.type);
    if (types.length || (message.type === 'gallery_list' && photos >= 0)) setTimeout(done, 100);
  };
  socket.onclose = done;
  setTimeout(done, 3000);
})"""

WS_OPEN = """async (path) => await new Promise((resolve) => {
  const socket = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + path);
  socket.onopen = () => { socket.close(); resolve('open'); };
  socket.onclose = () => resolve('closed');
  setTimeout(() => resolve('timeout'), 4000);
})"""


def png(color):
    output = BytesIO()
    Image.new("RGB", (96, 64), color).save(output, "PNG")
    return output.getvalue()


def image_payload(name, color):
    return {"name": name, "mimeType": "image/png", "buffer": png(color)}


class MultiUserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.resources = []
        cls.addClassCleanup(cls.cleanup_resources)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        cls.origin = f"http://127.0.0.1:{port}"
        cls.token = secrets.token_urlsafe(32)  # 43 characters; never printed
        data = tempfile.TemporaryDirectory()
        cls.resources.append(data.cleanup)
        cls.data_dir = Path(data.name)
        cls.log = tempfile.TemporaryFile(mode="w+b")
        cls.resources.append(cls.log.close)
        environment = dict(os.environ, ACCESSIBLE_AI_TOKEN=cls.token)
        environment.pop("OPENROUTER_API_KEY", None)
        cls.process = subprocess.Popen(
            [sys.executable, "-m", "accessible_ai", "--hosted", "--demo",
             "--data-dir", str(cls.data_dir), "--public-url", cls.origin,
             "--host", "127.0.0.1", "--port", str(port)],
            cwd=ROOT, env=environment, stdout=cls.log, stderr=subprocess.STDOUT,
            creationflags=0x08000000 if sys.platform == "win32" else 0,
        )
        cls.resources.append(cls.stop_app)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if cls.process.poll() is not None:
                raise RuntimeError("Hosted demo application exited during startup")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                    break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError("Hosted demo application did not start within 20 seconds")
        cls.playwright = sync_playwright().start()
        cls.resources.append(cls.playwright.stop)
        failures = []
        for channel in ("msedge", "chrome", None):
            try:
                options = {"channel": channel} if channel else {}
                cls.browser = cls.playwright.chromium.launch(
                    headless=True, timeout=12000, args=CAMERA_ARGS, **options)
                cls.resources.append(cls.browser.close)
                break
            except Exception as error:
                failures.append(str(error).splitlines()[0])
        else:
            raise RuntimeError("No headless browser available: " + "; ".join(failures))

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
        while cls.resources:
            try:
                cls.resources.pop()()
            except Exception:
                pass

    def new_page(self, **options):
        context = self.browser.new_context(
            viewport={"width": 390, "height": 844}, **options)
        context.set_default_timeout(15000)
        self.addCleanup(context.close)
        return context, context.new_page()

    def server_log(self):
        self.log.seek(0)
        return self.log.read().decode("utf-8", errors="replace")

    def add_person(self, admin, name):
        admin.get_by_label("Name", exact=True).fill(name)
        admin.get_by_role("button", name="Add person").click()
        expect(admin.get_by_role("listitem", name=name)).to_be_visible()
        return self.copy_link(admin, name)

    def copy_link(self, admin, name):
        """Press the person's Copy link button and read what landed on the clipboard."""
        admin.get_by_role("button", name=f"Copy link: {name}").click()
        expect(admin.get_by_role("button", name=f"Copy link: {name}")).to_contain_text("Copied")
        link = admin.evaluate("navigator.clipboard.readText()")
        self.assertRegex(link, r"^http://127\.0\.0\.1:\d+/\?key=[A-Za-z0-9_-]{20,}$")
        return link

    def join(self, link):
        """Open a personal link in a fresh browser: the app opens at once, with no sign-in."""
        context, page = self.new_page()
        page.goto(link)
        expect(page.get_by_role("button", name="Open settings")).to_be_visible()
        self.assertEqual(context.cookies(), [])  # the link is the credential, not a cookie
        return context, page

    @staticmethod
    def key_of(link):
        return link.split("?key=", 1)[1]

    def photo_count(self, user_dir):
        index = self.data_dir / "users" / user_dir / "photos" / "index.json"
        return len(json.loads(index.read_text(encoding="utf-8"))) if index.exists() else 0

    def test_two_people(self):
        # --- admin: no session shows the Google sign-in screen, never the people ---
        _, gate = self.new_page()
        gate.goto(self.origin + "/admin")
        expect(gate.get_by_role("heading", name="Owner sign-in")).to_be_visible()
        expect(gate.get_by_text("Google sign-in is not set up on the server yet.")).to_be_visible()
        self.assertEqual(gate.get_by_role("heading", name="People").is_visible(), False)
        gate.screenshot(path=str(SCREENSHOTS / "admin-signin.png"))
        # --- a wrong owner token (the hidden fallback) never shows people either ---
        _, wrong = self.new_page()
        wrong.goto(self.origin + "/admin?token=" + "w" * 43)
        expect(wrong.get_by_text("That owner token was not accepted.")).to_be_visible()
        self.assertNotIn("token=", wrong.url)  # the token is taken off the address bar
        self.assertEqual(wrong.get_by_role("heading", name="People").is_visible(), False)

        # --- admin: create Amina and Ben; Copy link copies each person's link ---
        _, admin = self.new_page(permissions=["clipboard-read", "clipboard-write"])
        admin.goto(self.origin + "/admin?token=" + self.token)
        expect(admin.get_by_role("heading", name="People")).to_be_visible()
        self.assertNotIn(self.token, admin.url)
        amina_link = self.add_person(admin, "Amina")
        ben_link = self.add_person(admin, "Ben")
        self.assertNotEqual(amina_link, ben_link)
        self.assertEqual(self.copy_link(admin, "Amina"), amina_link)  # the same link every time
        self.assertEqual(admin.get_by_role("button", name=re.compile("New personal link")).count(), 0)
        admin.screenshot(path=str(SCREENSHOTS / "admin-mobile.png"), full_page=True)

        # --- both open their personal links in separate browsers ---
        amina_context, amina = self.join(amina_link)
        ben_context, ben = self.join(ben_link)

        # --- Amina uploads a photo and gets a demo answer ---
        amina.get_by_label("Upload multiple images").set_input_files(image_payload("a.png", "#268977"))
        expect(amina.get_by_role("button", name=re.compile(r"Send 1 collected picture"))).to_be_visible()
        amina.get_by_role("button", name=re.compile(r"Send 1 collected picture")).click()
        amina.get_by_role("button", name=re.compile(r"Open all AI chats")).click()
        amina.get_by_role("list", name="AI chat history").get_by_role("button").first.click()
        expect(amina.get_by_role("article", name=re.compile(DEMO_TEXT))).to_be_visible()
        # Everything lives in Amina's folder; the owner's is untouched.
        self.assertEqual(self.photo_count("owner"), 0)
        amina_dir = self.person_dir_with_photos()
        self.assertEqual(self.photo_count(amina_dir), 1)

        # --- Ben's gallery stays empty ---
        ben.get_by_role("button", name=re.compile(r"Open all AI chats")).click()
        expect(ben.get_by_text("0 conversations")).to_be_visible()
        expect(ben.get_by_role("article", name=re.compile(DEMO_TEXT))).to_have_count(0)

        # --- Ben cannot fetch Amina's photo by id ---
        photo = json.loads((self.data_dir / "users" / amina_dir / "photos" / "index.json")
                           .read_text(encoding="utf-8"))[0]
        reply = ben.evaluate(WS_ASK, {"message": {"type": "gallery_get", "id": photo["id"]}})
        self.assertNotIn("gallery_photo", reply["types"])
        self.assertIn("error", reply["types"])
        reply = ben.evaluate(WS_ASK, {"message": {"type": "gallery_list"}})
        self.assertEqual(reply["photos"], 0)
        # A personal link cannot open the camera or admin sockets either.
        ben_key = self.key_of(ben_link)
        self.assertEqual(ben.evaluate(WS_OPEN, f"/ws?preview=1&admin=1&key={ben_key}"), "closed")
        self.assertEqual(ben.evaluate(WS_OPEN, f"/ws?key={ben_key}"), "closed")
        self.assertEqual(ben.evaluate(WS_OPEN, f"/ws?preview=1&key={ben_key}"), "open")

        # --- anyone with Amina's link sees Amina's chats, in any browser ---
        _, friend = self.join(amina_link)
        self.assertEqual(friend.evaluate(WS_ASK, {"message": {"type": "gallery_list"}})["photos"], 1)
        friend.get_by_role("button", name=re.compile(r"Open all AI chats")).click()
        friend.get_by_role("list", name="AI chat history").get_by_role("button").first.click()
        expect(friend.get_by_role("article", name=re.compile(DEMO_TEXT))).to_be_visible()

        # --- Amina's share page works with no cookies; a wrong token does not ---
        share_token = photo["share_token"]
        _, stranger = self.new_page()
        response = stranger.goto(f"{self.origin}/share/{share_token}")
        self.assertEqual(response.status, 200)
        expect(stranger.get_by_role("img", name="Shared photo")).to_be_visible()
        self.assertEqual(stranger.context.cookies(), [])
        self.assertEqual(stranger.goto(f"{self.origin}/share/{'x' * 43}").status, 404)

        # --- Amina pairs a camera phone; its photo shows up only for her ---
        amina.get_by_role("button", name="Back to all AI chats").click()
        amina.get_by_role("button", name="Open settings").click()
        amina.get_by_role("radio", name="Paired Phone Camera").click()
        amina.get_by_role("button", name="Pair a camera phone").click()
        pairing = amina.get_by_label("Pairing link").input_value()
        self.assertRegex(pairing, r"^http://127\.0\.0\.1:\d+/pair/[A-Za-z0-9_-]{20,}$")
        expect(amina.get_by_text("Open this link on the camera phone within 10 minutes")).to_be_visible()
        camera_context = self.browser.new_context(permissions=["camera"], viewport={"width": 390, "height": 844})
        camera_context.set_default_timeout(15000)
        self.addCleanup(camera_context.close)
        camera = camera_context.new_page()
        camera.goto(pairing)
        camera.get_by_role("button", name="Connect this phone as the camera").click()
        camera.wait_for_url(self.origin + "/phone-camera.html")
        capture = camera.get_by_role("button", name="Capture photo")
        expect(capture).to_be_enabled(timeout=20000)
        capture.click()
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and self.photo_count(amina_dir) < 2:
            time.sleep(0.2)
        self.assertEqual(self.photo_count(amina_dir), 2)
        self.assertEqual(self.photo_count("owner"), 0)
        amina.get_by_role("button", name="Go back").click()
        # The camera photo is pending, so it waits in Amina's camera view, not in the chat list.
        amina.get_by_role("button", name="Open camera preview").click()
        expect(amina.get_by_role("button", name=re.compile(r"Send 1 collected picture"))).to_be_visible()
        ben.get_by_role("button", name="Open camera preview").click()
        expect(ben.get_by_role("button", name=re.compile(r"Open all AI chats \(0\)"))).to_be_visible()
        expect(ben.get_by_role("button", name=re.compile(r"collected picture"))).to_have_count(0)
        self.assertEqual(ben.evaluate(WS_ASK, {"message": {"type": "gallery_list"}})["photos"], 0)
        self.assertEqual(amina.evaluate(WS_ASK, {"message": {"type": "gallery_list"}})["photos"], 2)
        # The pairing link works once.
        _, again = self.new_page()
        again.goto(pairing)
        again.get_by_role("button", name="Connect this phone as the camera").click()
        expect(again.get_by_role("status")).to_contain_text("This link no longer works")

        # --- admin revokes Ben; Ben is cut off, Amina is not ---
        admin.on("dialog", lambda dialog: dialog.accept())
        admin.get_by_role("listitem", name="Ben").get_by_text(re.compile("and more")).click()
        admin.get_by_role("button", name="Revoke person: Ben").click()
        expect(ben.get_by_role("heading", name="Access was removed.")).to_be_visible()
        expect(ben.get_by_role("button", name="Open settings")).to_have_count(0)
        expect(admin.get_by_role("listitem", name="Ben")).to_contain_text("Revoked")
        expect(admin.get_by_role("button", name="Copy link: Ben")).to_have_count(0)
        self.assertEqual(amina.evaluate(WS_ASK, {"message": {"type": "gallery_list"}})["photos"], 2)
        expect(amina.get_by_role("heading", name="Access was removed.")).to_have_count(0)
        # Ben's link no longer opens a socket. (A browser cannot tell a refused handshake from
        # an outage, so a page reload shows no special message; only a live socket gets the 1008.)
        _, late = self.new_page()
        late.goto(ben_link)
        self.assertEqual(late.evaluate(WS_OPEN, f"/ws?preview=1&key={ben_key}"), "closed")

        # --- links sent before this change (/join/<code>) open the app the same way ---
        cara_link = self.add_person(admin, "Cara")
        cara_context, cara = self.new_page()
        cara.goto(f"{self.origin}/join/{self.key_of(cara_link)}")
        cara.wait_for_url(cara_link)
        expect(cara.get_by_role("button", name="Open settings")).to_be_visible()
        self.assertEqual(cara_context.cookies(), [])

        # --- copying Cara's link again changes nothing for her open page ---
        self.assertEqual(self.copy_link(admin, "Cara"), cara_link)
        expect(cara.get_by_role("heading", name="Access was removed.")).to_have_count(0)
        admin.set_viewport_size({"width": 1200, "height": 900})
        admin.screenshot(path=str(SCREENSHOTS / "admin-desktop.png"), full_page=True)

        # --- the server log holds no secrets ---
        log = self.server_log()
        for secret in (self.token, share_token, self.key_of(amina_link),
                       pairing.rsplit("/", 1)[1]):
            self.assertNotIn(secret, log)
        self.assertNotIn("__Host-aai", log)
        self.assertNotIn("Set-Cookie", log)

    def person_dir_with_photos(self):
        for folder in sorted((self.data_dir / "users").iterdir()):
            if folder.name != "owner" and self.photo_count(folder.name):
                return folder.name
        self.fail("No person has photos")


if __name__ == "__main__":
    unittest.main()
