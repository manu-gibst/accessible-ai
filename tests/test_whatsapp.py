import asyncio
import json
from io import BytesIO
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock
from urllib.error import HTTPError
from urllib.request import urlopen

from PIL import Image

from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from accessible_ai.server import Application
from accessible_ai.photos import PhotoStore
from accessible_ai.state import ResponseState
from accessible_ai.whatsapp import WhatsAppDelivery, normalize_numbers


class WhatsAppSettingsTests(unittest.TestCase):
    def test_numbers_are_validated_deduplicated_and_saved_without_answers(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "recipients.json"
            config = WhatsAppDelivery(path, send=AsyncMock())
            status = config.set_numbers(["+92 343 258 2523", "+923432582523"])
            self.assertEqual(status["numbers"], ["+923432582523"])
            self.assertEqual(WhatsAppDelivery(path, send=AsyncMock()).numbers, ["+923432582523"])
            self.assertEqual(json.loads(path.read_text()), {"numbers": ["+923432582523"]})
            with self.assertRaisesRegex(ValueError, "country code"):
                config.set_numbers(["3432582523"])
            self.assertEqual(config.numbers, ["+923432582523"])

    def test_more_than_five_numbers_rejected(self):
        with self.assertRaisesRegex(ValueError, "up to 5"):
            normalize_numbers([f"+12345678{i}" for i in range(6)])

    def test_phone_keyboard_lookalike_plus_and_invisible_space_are_normalized(self):
        self.assertEqual(normalize_numbers(["＋85212345678", "+852\u200b12345678"]),
                         ["+85212345678"])


class WhatsAppDeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_share_page_is_public_read_only_and_escapes_answer(self):
        with tempfile.TemporaryDirectory() as directory:
            photos = PhotoStore(Path(directory) / "photos")
            item = photos.add(self._image())
            photos.processing(item["id"])
            photos.complete_ai(item["id"], '<script>alert("x")</script>')
            token = photos.get(item["id"])["share_token"]
            app = Application(ResponseState(), AsyncMock(), token="0123456789abcdef",
                              photos=photos)
            server = await serve(app.connection, "127.0.0.1", 0,
                                 process_request=app.http_request)
            base = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
            def read(path):
                try:
                    with urlopen(base + path, timeout=3) as response:
                        return response.status, response.read(), response.headers
                except HTTPError as error:
                    with error:
                        return error.code, b"", error.headers
            try:
                status, body, headers = await asyncio.to_thread(read, f"/share/{token}")
                self.assertEqual(status, 200)
                self.assertIn(b"&lt;script&gt;", body)
                self.assertNotIn(b"<script>", body)
                self.assertIn(b'/vendor/answer-renderer.js', body)
                self.assertIn(b'/vendor/share-page.js', body)
                self.assertEqual(headers["Referrer-Policy"], "no-referrer")
                self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
                status, body, _ = await asyncio.to_thread(read, f"/share/{token}/image")
                self.assertEqual(status, 200)
                self.assertTrue(body.startswith(b"\xff\xd8\xff"))
                self.assertEqual((await asyncio.to_thread(read, "/share/" + "a" * 43))[0], 404)
                photos.remove(item["id"])
                self.assertEqual((await asyncio.to_thread(read, f"/share/{token}"))[0], 404)
            finally:
                server.close()
                await server.wait_closed()

    @staticmethod
    def _image():
        image = BytesIO()
        Image.new("RGB", (8, 8), "white").save(image, format="PNG")
        return image.getvalue()

    async def test_completed_answer_goes_once_to_each_saved_number(self):
        with tempfile.TemporaryDirectory() as directory:
            send = AsyncMock()
            notify = AsyncMock()
            config = WhatsAppDelivery(Path(directory) / "recipients.json", send=send)
            config.set_numbers(["+12345678901", "+19876543210"])
            await config.deliver("The answer is 42.", notify, photo=b"test-jpeg")
            self.assertEqual(send.await_count, 2)
            self.assertEqual(send.await_args_list[0].args, ("+12345678901", "The answer is 42.", b"test-jpeg"))
            self.assertEqual(send.await_args_list[1].args, ("+19876543210", "The answer is 42.", b"test-jpeg"))
            self.assertEqual(notify.await_args_list[-1].args[0]["state"], "sent")

    async def test_removed_number_is_skipped_while_answer_waits_in_queue(self):
        with tempfile.TemporaryDirectory() as directory:
            first_started = asyncio.Event()
            release_first = asyncio.Event()

            async def send(number, _answer, _photo):
                if number == "+12345678901":
                    first_started.set()
                    await release_first.wait()

            notify = AsyncMock()
            config = WhatsAppDelivery(Path(directory) / "recipients.json", send=send)
            config.set_numbers(["+12345678901", "+19876543210"])
            task = asyncio.create_task(config.deliver("Answer", notify, tuple(config.numbers), b"test-jpeg"))
            await asyncio.wait_for(first_started.wait(), 2)
            config.set_numbers(["+12345678901"])
            release_first.set()
            await task
            self.assertEqual(notify.await_args_list[-1].args[0], {
                "type": "whatsapp_delivery", "number": "+19876543210", "state": "skipped",
            })

    async def test_regular_upload_does_not_send_a_gallery_link(self):
        with tempfile.TemporaryDirectory() as directory:
            send = AsyncMock()
            config = WhatsAppDelivery(Path(directory) / "recipients.json", send=send)
            provider = AsyncMock()
            provider.generate.return_value = "Answer text"
            app = Application(ResponseState(), provider, token="0123456789abcdef", whatsapp=config)
            server = await serve(app.connection, "127.0.0.1", 0, process_request=app.http_request)
            port = server.sockets[0].getsockname()[1]
            try:
                async with connect(f"ws://127.0.0.1:{port}/ws?preview=1&token=0123456789abcdef") as ws:
                    await ws.recv()
                    await ws.recv()
                    await ws.send(json.dumps({"type": "whatsapp_set", "numbers": ["+12345678901"]}))
                    self.assertEqual(json.loads(await ws.recv())["numbers"], ["+12345678901"])
                    image = BytesIO()
                    Image.new("RGB", (8, 8), "white").save(image, format="PNG")
                    app.owner.submit(image.getvalue())
                    await asyncio.wait_for(app.owner.job, 3)
                    await asyncio.sleep(0.1)
                    self.assertEqual(send.await_count, 0)
            finally:
                server.close()
                await server.wait_closed()

    async def test_liked_gallery_photo_sends_its_image_with_share_link(self):
        with tempfile.TemporaryDirectory() as directory:
            send = AsyncMock()
            config = WhatsAppDelivery(Path(directory) / "recipients.json", send=send)
            config.set_numbers(["+12345678901"])
            provider = AsyncMock()
            provider.generate.return_value = "Gallery answer"
            photos = PhotoStore(Path(directory) / "photos")
            image = BytesIO()
            Image.new("RGB", (8, 8), "white").save(image, format="PNG")
            item = photos.add(image.getvalue())
            app = Application(ResponseState(), provider, token="0123456789abcdef",
                              whatsapp=config, photos=photos,
                              share_origin="https://manu.wiphk.com")
            app.owner.state.begin()
            photos.processing(item["id"])
            await app.owner.generate_gallery(item["id"], image.getvalue(), "")
            await asyncio.sleep(0.1)
            self.assertEqual(send.await_count, 1)
            number, answer, photo = send.await_args.args
            self.assertEqual(number, "+12345678901")
            self.assertEqual(answer, "https://manu.wiphk.com/share/" +
                             photos.get(item["id"])["share_token"])
            self.assertNotIn("Gallery answer", answer)
            self.assertTrue(photo.startswith(b"\xff\xd8\xff"))


from unittest.mock import patch

from accessible_ai.whatsapp import AUTH_VARIABLE


class FakeProcess:
    returncode = 0

    async def communicate(self, payload):
        return b'{"sent":true}', b""


class WhatsAppAuthFolderTests(unittest.IsolatedAsyncioTestCase):
    async def send_with(self, auth_dir):
        with tempfile.TemporaryDirectory() as folder:
            skill = Path(folder) / "link.cjs"
            skill.write_text("// anchor", encoding="utf-8")
            delivery = WhatsAppDelivery(Path(folder) / "recipients.json", skill_script=skill,
                                        auth_dir=auth_dir)
            with patch("asyncio.create_subprocess_exec", return_value=FakeProcess()) as started:
                await delivery._send("+15551234567", "answer", b"\xff\xd8photo")
            return started.call_args.kwargs["env"]

    async def test_auth_folder_is_passed_to_the_sender(self):
        env = await self.send_with(Path("/var/lib/accessible-ai/whatsapp-auth"))
        self.assertEqual(Path(env[AUTH_VARIABLE]), Path("/var/lib/accessible-ai/whatsapp-auth"))
        self.assertIn("PATH", env)  # the rest of the environment is kept

    async def test_without_auth_folder_the_environment_is_inherited(self):
        self.assertIsNone(await self.send_with(None))
