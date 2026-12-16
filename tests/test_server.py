import asyncio
import base64
import contextlib
from io import BytesIO
import json
from pathlib import Path
import re
import tempfile
import threading
import unittest
from unittest.mock import AsyncMock, Mock

import httpx
from PIL import Image
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve
from websockets.exceptions import InvalidStatus

from accessible_ai.server import Application, normalize_image, preview_jpeg
from accessible_ai.photos import PhotoStore
from accessible_ai.page_check import PageCheck
from accessible_ai.state import ResponseState


@contextlib.asynccontextmanager
async def phone_camera(url):
    """A connected phone that has registered; the status and stream_control messages are consumed."""
    async with connect(url) as camera:
        await camera.recv()  # status
        await camera.send(json.dumps({"type": "camera_register", "source": "phone"}))
        await camera.recv()  # stream_control
        yield camera


def image_bytes():
    output = BytesIO()
    Image.new("RGB", (8, 8), "white").save(output, "PNG")
    return output.getvalue()


class ServerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.claude = AsyncMock()
        self.claude.generate.return_value = "Image answer"
        self.state = ResponseState()
        self.app = Application(self.state, self.claude)
        self.workspace = self.app.workspace("owner")
        self.server = await serve(self.app.connection, "127.0.0.1", 0,
                                  process_request=self.app.http_request)
        self.port = self.server.sockets[0].getsockname()[1]
        self.url = f"ws://127.0.0.1:{self.port}/ws"

    async def asyncTearDown(self):
        self.server.close()
        await self.server.wait_closed()
        if self.workspace.job:
            await self.workspace.job

    async def test_classic_page_is_served_without_pairing_controls(self):
        async with httpx.AsyncClient() as client:
            response = await client.get(f"http://127.0.0.1:{self.port}/classic")
            self.assertEqual(response.status_code, 200)
            self.assertIn("Take a photo", response.text)
            self.assertNotIn("Pairing token", response.text)
            self.assertEqual(response.headers["Cache-Control"], "no-store")

    async def test_skill_download_is_served_as_a_zip(self):
        built = Path(__file__).parents[1] / "accessible_ai" / "web" / "downloads" / "build-knowledge-pack.zip"
        if not built.is_file():
            self.skipTest("Run the web-ui build to copy the skill zip into accessible_ai/web/downloads/.")
        async with httpx.AsyncClient() as client:
            response = await client.get(f"http://127.0.0.1:{self.port}/downloads/build-knowledge-pack.zip")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["Content-Type"], "application/zip")
            self.assertEqual(response.content, built.read_bytes())

    async def test_clearlens_page_and_its_static_files_are_served(self):
        async with httpx.AsyncClient() as client:
            page = await client.get(f"http://127.0.0.1:{self.port}/")
            self.assertEqual(page.status_code, 200)
            self.assertIn("ClearLens AI", page.text)
            self.assertNotIn("Pairing token", page.text)
            script = re.search(r'src="(/_next/static/[^"]+\.js)"', page.text).group(1)
            asset = await client.get(f"http://127.0.0.1:{self.port}{script}")
            self.assertEqual(asset.status_code, 200)
            self.assertTrue(asset.headers["Content-Type"].startswith("text/javascript"))
            missing = await client.get(f"http://127.0.0.1:{self.port}/_next/missing.js")
            self.assertEqual(missing.status_code, 404)
        # Send literal ../ segments, which an HTTP client library would normalize away.
        for path in ("/_next/../classic.html", "/_next/static/../../classic.html"):
            reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
            writer.write(f"GET {path} HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n".encode())
            await writer.drain()
            status_line = (await reader.readline()).decode()
            writer.close()
            self.assertIn(" 404 ", status_line, path)

    async def test_an_unregistered_camera_connection_cannot_do_anything(self):
        async with connect(self.url) as camera:
            await camera.recv()  # status
            await camera.send(json.dumps({"type": "stream_frame", "data": "AAAA"}))
            reply = json.loads(await camera.recv())
            self.assertEqual(reply["type"], "error")
            self.assertIn("Register", reply["message"])

    async def test_the_wearable_stream_source_is_gone(self):
        async with connect(self.url + "?preview=1") as viewer:
            await viewer.recv()
            await viewer.recv()  # camera_state
            await viewer.send(json.dumps({"type": "stream_subscribe", "source": "wearable",
                                          "enabled": True}))
            reply = json.loads(await viewer.recv())
            self.assertEqual((reply["type"], reply["message"]), ("error", "Unknown camera source."))

    async def test_capture_photo_needs_a_registered_phone(self):
        async with connect(self.url) as camera:
            await camera.recv()  # status
            await camera.send(json.dumps({"type": "capture_photo", "data": "AAAA"}))
            reply = json.loads(await camera.recv())
            self.assertEqual(reply["type"], "error")
            self.assertIn("Register", reply["message"])

    async def test_socket_connects_without_pairing(self):
        async with connect(self.url) as websocket:
            self.assertEqual(json.loads(await websocket.recv())["phase"], "idle")
        self.claude.generate.assert_not_called()

    async def test_knowledge_upload_reaches_next_photo_and_can_be_cleared(self):
        publisher = asyncio.create_task(self.app.publish())
        try:
            async with connect(self.url + "?preview=1") as websocket:
                await websocket.recv()
                await websocket.recv()  # camera_state
                await websocket.send(json.dumps({"type": "knowledge_status"}))
                self.assertEqual(json.loads(await websocket.recv())["documents"], [])
                await websocket.send(json.dumps({
                    "type": "knowledge_replace",
                    "files": [{"name": "lesson.md", "data": base64.b64encode(b"The answer is 42.").decode()}],
                }))
                status = json.loads(await websocket.recv())
                self.assertEqual(status["documents"], ["lesson.md"])
                await websocket.send(json.dumps({"type": "image", "data": base64.b64encode(image_bytes()).decode()}))
                while True:
                    message = json.loads(await asyncio.wait_for(websocket.recv(), 2))
                    if message.get("phase") == "ready":
                        break
                snapshot = self.claude.generate.call_args.args[2]
                self.assertEqual(snapshot.documents[0][0], "lesson.md")
                await websocket.send(json.dumps({"type": "knowledge_clear"}))
                self.assertEqual(json.loads(await websocket.recv())["documents"], [])
        finally:
            publisher.cancel()
            await asyncio.gather(publisher, return_exceptions=True)

    async def test_upload_triggers_generation_and_status_broadcast(self):
        publisher = asyncio.create_task(self.app.publish())
        try:
            async with connect(self.url + "?preview=1") as websocket:
                self.assertEqual(json.loads(await websocket.recv())["phase"], "idle")
                await websocket.recv()  # camera_state
                await websocket.send(json.dumps({"type": "image", "data": base64.b64encode(image_bytes()).decode(), "prompt": "Solve this"}))
                for attempt in range(10):
                    message = json.loads(await asyncio.wait_for(websocket.recv(), 2))
                    if message.get("phase") == "ready":
                        break
                self.assertEqual(message["response"], "Image answer")
                self.claude.generate.assert_awaited_once()
                self.assertEqual(self.claude.generate.call_args.args[1], "Solve this")
        finally:
            publisher.cancel()
            await asyncio.gather(publisher, return_exceptions=True)

    async def test_formatted_answer_keeps_plain_text_for_typing(self):
        self.claude.generate.return_value = "## Proof\n\n1. **Base case:** $2^2=4>3$."
        publisher = asyncio.create_task(self.app.publish())
        try:
            async with connect(self.url + "?preview=1") as websocket:
                await websocket.recv()
                await websocket.recv()  # camera_state
                await websocket.send(json.dumps({
                    "type": "image", "data": base64.b64encode(image_bytes()).decode(),
                }))
                while True:
                    message = json.loads(await asyncio.wait_for(websocket.recv(), 2))
                    if message.get("phase") == "ready":
                        break
                self.assertEqual(message["formatted_response"],
                                 "## Proof\n\n1. **Base case:** $2^2=4>3$.")
                self.assertEqual(message["response"], "Proof\n\n1. Base case: 2^2=4>3.")
                self.assertEqual(self.state.text, message["response"])
        finally:
            publisher.cancel()
            await asyncio.gather(publisher, return_exceptions=True)

    async def test_photo_preview_reaches_browser_viewer_but_not_camera_client(self):
        publisher = asyncio.create_task(self.app.publish())
        try:
            async with connect(self.url + "?preview=1") as viewer, phone_camera(self.url) as camera:
                await viewer.recv()
                await viewer.recv()  # camera_state
                await viewer.recv()  # camera_presence
                await camera.send(json.dumps({
                    "type": "image", "data": base64.b64encode(image_bytes()).decode(),
                }))
                preview = json.loads(await asyncio.wait_for(viewer.recv(), 2))
                self.assertEqual(preview["type"], "image_preview")
                self.assertTrue(preview["staged"])
                self.claude.generate.assert_not_called()
                self.assertEqual(self.state.snapshot()["request_id"], 0)
                await viewer.send(json.dumps({
                    "type": "submit_camera", "capture_id": preview["capture_id"],
                }))
                viewer_messages = [preview]
                camera_messages = []
                while not any(item.get("phase") == "ready" for item in viewer_messages):
                    viewer_messages.append(json.loads(await asyncio.wait_for(viewer.recv(), 2)))
                while not any(item.get("phase") == "ready" for item in camera_messages):
                    camera_messages.append(json.loads(await asyncio.wait_for(camera.recv(), 2)))
                previews = [item for item in viewer_messages if item["type"] == "image_preview"]
                self.assertEqual(len(previews), 1)
                self.assertEqual(previews[0]["request_id"], 1)
                with Image.open(BytesIO(base64.b64decode(previews[0]["data"]))) as image:
                    self.assertEqual(image.format, "JPEG")
                    self.assertEqual(image.size, (8, 8))
                    self.assertFalse(image.info.get("exif"))
                self.assertEqual(sum(item["type"] == "camera_submitted"
                                     for item in camera_messages), 1)
                self.assertTrue(all(item["type"] in {"status", "camera_submitted"}
                                    for item in camera_messages))
        finally:
            publisher.cancel()
            await asyncio.gather(publisher, return_exceptions=True)

    async def test_capture_gallery_stream_and_ai_result(self):
        with tempfile.TemporaryDirectory() as directory:
            self.workspace.photos = PhotoStore(directory)
            publisher = asyncio.create_task(self.app.publish())
            try:
                async with connect(self.url + "?preview=1") as viewer, phone_camera(self.url) as camera:
                    await viewer.recv()  # status
                    await viewer.recv()  # camera_state
                    await viewer.recv()  # camera_presence
                    await viewer.send(json.dumps({"type": "stream_subscribe", "enabled": True}))
                    self.assertEqual(json.loads(await camera.recv()),
                                     {"type": "stream_control", "enabled": True})
                    jpeg = BytesIO()
                    Image.new("RGB", (160, 120), "red").save(jpeg, "JPEG")
                    encoded = base64.b64encode(jpeg.getvalue()).decode()
                    await camera.send(json.dumps({"type": "stream_frame", "data": encoded}))
                    self.assertEqual(json.loads(await viewer.recv())["type"], "stream_frame")
                    await camera.send(json.dumps({"type": "capture_photo", "data": encoded}))
                    captured = json.loads(await camera.recv())
                    self.assertEqual(captured["type"], "gallery_captured")
                    gallery = json.loads(await viewer.recv())
                    self.assertEqual(gallery["photos"][0]["state"], "Pending")
                    photo_id = captured["id"]
                    await viewer.send(json.dumps({"type": "gallery_like", "id": photo_id}))
                    while True:
                        gallery = json.loads(await asyncio.wait_for(viewer.recv(), 2))
                        if gallery.get("type") == "gallery_list" and gallery["photos"][0]["ai_status"] == "done":
                            break
                    self.assertEqual(gallery["photos"][0]["ai_status"], "done")
                    self.assertEqual(gallery["photos"][0]["state"], "Processing")
                    self.assertEqual(gallery["photos"][0]["answer"], "Image answer")
                    await viewer.send(json.dumps({"type": "gallery_finish", "id": photo_id}))
                    while True:
                        gallery = json.loads(await asyncio.wait_for(viewer.recv(), 2))
                        if gallery.get("type") == "gallery_list":
                            break
                    self.assertEqual(gallery["photos"][0]["state"], "Finished")
                    await viewer.send(json.dumps({"type": "gallery_remove", "id": photo_id}))
                    while True:
                        gallery = json.loads(await asyncio.wait_for(viewer.recv(), 2))
                        if gallery.get("type") == "gallery_list":
                            break
                    self.assertEqual(gallery["photos"], [])
            finally:
                publisher.cancel()
                await asyncio.gather(publisher, return_exceptions=True)

    async def test_several_photos_become_one_claude_chat_with_one_answer(self):
        chat = Mock()
        chat.start_session.return_value = "11111111-1111-4111-8111-111111111111"
        chat.answer = AsyncMock(return_value="One answer for both")
        chat.remove = Mock()
        self.app.chat_provider = chat
        with tempfile.TemporaryDirectory() as directory:
            self.workspace.photos = PhotoStore(directory)
            ids = [self.workspace.photos.add(image_bytes())["id"] for _ in range(2)]
            publisher = asyncio.create_task(self.app.publish())
            try:
                async with connect(self.url + "?preview=1") as viewer:
                    await viewer.recv()
                    await viewer.recv()
                    await viewer.send(json.dumps({"type": "gallery_like", "ids": ids,
                                                  "prompt": "Compare"}))
                    while True:
                        gallery = json.loads(await asyncio.wait_for(viewer.recv(), 3))
                        if gallery.get("type") == "gallery_list" and any(
                                item["ai_status"] == "done" for item in gallery["photos"]):
                            break
                    by_id = {item["id"]: item for item in gallery["photos"]}
                    self.assertEqual(by_id[ids[0]]["answer"], "One answer for both")
                    self.assertEqual(by_id[ids[0]]["photo_ids"], ids)
                    self.assertEqual(by_id[ids[1]]["merged_into"], ids[0])
                    _, session, images, instruction = chat.answer.await_args.args
                    self.assertEqual(session, "11111111-1111-4111-8111-111111111111")
                    self.assertEqual(len(images), 2)
                    self.assertIn("Compare", instruction)
                    await viewer.send(json.dumps({"type": "gallery_remove", "id": ids[0]}))
                    while True:
                        gallery = json.loads(await asyncio.wait_for(viewer.recv(), 3))
                        if gallery.get("type") == "gallery_list":
                            break
                    self.assertEqual(gallery["photos"], [])
                    chat.remove.assert_called_once_with(ids[0])
            finally:
                publisher.cancel()
                await asyncio.gather(publisher, return_exceptions=True)

    async def test_follow_up_question_is_answered_in_the_same_chat(self):
        chat = Mock()
        chat.start_session.return_value = "11111111-1111-4111-8111-111111111111"
        chat.answer = AsyncMock(return_value="First answer")
        chat.follow_up = AsyncMock(return_value="Second answer")
        chat.remove = Mock()
        self.app.chat_provider = chat
        with tempfile.TemporaryDirectory() as directory:
            self.workspace.photos = PhotoStore(directory)
            photo_id = self.workspace.photos.add(image_bytes())["id"]
            publisher = asyncio.create_task(self.app.publish())
            try:
                async with connect(self.url + "?preview=1") as viewer:
                    await viewer.recv()
                    await viewer.recv()

                    async def wait(check):
                        while True:
                            gallery = json.loads(await asyncio.wait_for(viewer.recv(), 3))
                            if gallery.get("type") == "gallery_list" and check(gallery["photos"][0]):
                                return gallery["photos"][0]

                    await viewer.send(json.dumps({"type": "gallery_like", "id": photo_id}))
                    await wait(lambda item: item["ai_status"] == "done")
                    await viewer.send(json.dumps({"type": "gallery_follow_up", "id": photo_id,
                                                  "text": "  Why?  "}))
                    photo = await wait(lambda item: bool(item.get("turns")))
                    self.assertEqual(photo["turns"][0]["question"], "Why?")
                    self.assertEqual(photo["turns"][0]["answer"], "Second answer")
                    self.assertNotIn("pending_question", photo)
                    args = chat.follow_up.await_args.args
                    self.assertEqual(args[0], photo_id)
                    self.assertEqual(args[1], "11111111-1111-4111-8111-111111111111")
                    self.assertEqual(len(args[2]), 1)
                    self.assertEqual(args[4], "First answer")
                    self.assertEqual(args[5], [])
                    self.assertEqual(args[6], "Why?")
                    # A second question carries the first exchange.
                    await viewer.send(json.dumps({"type": "gallery_follow_up", "id": photo_id,
                                                  "text": "And?"}))
                    await wait(lambda item: len(item.get("turns", [])) == 2)
                    self.assertEqual(chat.follow_up.await_args.args[5][0]["answer"], "Second answer")
                    # Empty text and unanswered photos are refused.
                    await viewer.send(json.dumps({"type": "gallery_follow_up", "id": photo_id, "text": " "}))
                    while json.loads(await asyncio.wait_for(viewer.recv(), 3)).get("type") != "error":
                        pass
            finally:
                publisher.cancel()
                await asyncio.gather(publisher, return_exceptions=True)

    async def test_follow_up_without_a_chat_provider_or_answer_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            self.workspace.photos = PhotoStore(directory)
            photo_id = self.workspace.photos.add(image_bytes())["id"]
            async with connect(self.url + "?preview=1") as viewer:
                await viewer.recv()
                await viewer.recv()
                await viewer.send(json.dumps({"type": "gallery_follow_up", "id": photo_id, "text": "Why?"}))
                while True:
                    message = json.loads(await asyncio.wait_for(viewer.recv(), 3))
                    if message.get("type") == "error":
                        break
            self.assertIn("Claude Code", message["message"])
            self.assertEqual(self.workspace.state.snapshot()["phase"], "idle")

    async def test_several_photos_without_claude_chats_are_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            self.workspace.photos = PhotoStore(directory)
            ids = [self.workspace.photos.add(image_bytes())["id"] for _ in range(2)]
            async with connect(self.url + "?preview=1") as viewer:
                await viewer.recv()
                await viewer.recv()
                await viewer.send(json.dumps({"type": "gallery_like", "ids": ids}))
                while True:
                    message = json.loads(await asyncio.wait_for(viewer.recv(), 3))
                    if message.get("type") == "error":
                        break
                self.assertIn("Claude Code", message["message"])
            self.assertEqual(self.workspace.photos.get(ids[0])["state"], "Pending")

    async def test_discard_releases_camera_for_a_new_photo_without_ai(self):
        async with connect(self.url + "?preview=1") as viewer, phone_camera(self.url) as camera:
            await viewer.recv()
            await viewer.recv()  # camera_state
            await viewer.recv()  # camera_presence
            photo = json.dumps({"type": "image", "data": base64.b64encode(image_bytes()).decode()})
            await camera.send(photo)
            first = json.loads(await asyncio.wait_for(viewer.recv(), 2))
            await viewer.send(json.dumps({
                "type": "discard_camera", "capture_id": first["capture_id"],
            }))
            self.assertEqual(json.loads(await asyncio.wait_for(viewer.recv(), 2))["type"],
                             "camera_discarded")
            self.assertEqual(json.loads(await asyncio.wait_for(camera.recv(), 2))["type"],
                             "error")
            await camera.send(photo)
            second = json.loads(await asyncio.wait_for(viewer.recv(), 2))
            self.assertGreater(second["capture_id"], first["capture_id"])
            self.claude.generate.assert_not_called()

    async def test_new_camera_photo_replaces_pending_photo_without_ai(self):
        async with connect(self.url + "?preview=1") as viewer, phone_camera(self.url) as camera:
            await viewer.recv()
            await viewer.recv()  # camera_state
            await viewer.recv()  # camera_presence
            first_image = json.dumps({
                "type": "image", "data": base64.b64encode(image_bytes()).decode(),
            })
            output = BytesIO()
            Image.new("RGB", (16, 12), "blue").save(output, "PNG")
            second_image = json.dumps({
                "type": "image", "data": base64.b64encode(output.getvalue()).decode(),
            })
            await camera.send(first_image)
            first = json.loads(await asyncio.wait_for(viewer.recv(), 2))
            await camera.send(second_image)
            second = json.loads(await asyncio.wait_for(viewer.recv(), 2))
            self.assertGreater(second["capture_id"], first["capture_id"])
            with Image.open(BytesIO(base64.b64decode(second["data"]))) as preview:
                self.assertEqual(preview.size, (16, 12))
            self.assertEqual(self.workspace.staged_photo.capture_id, second["capture_id"])
            self.claude.generate.assert_not_called()

    async def test_camera_can_stage_next_photo_while_previous_answer_generates(self):
        started = asyncio.Event()
        release = asyncio.Event()

        async def generate(image, prompt):
            if not started.is_set():
                started.set()
                await release.wait()
                return "First answer"
            return "Second answer"

        async def receive_until(websocket, predicate):
            while True:
                message = json.loads(await asyncio.wait_for(websocket.recv(), 3))
                if predicate(message):
                    return message

        self.claude.generate.side_effect = generate
        publisher = asyncio.create_task(self.app.publish())
        try:
            async with connect(self.url + "?preview=1") as viewer, phone_camera(self.url) as camera:
                await viewer.recv()
                await viewer.recv()  # camera_state
                await viewer.recv()  # camera_presence
                photo = json.dumps({
                    "type": "image", "data": base64.b64encode(image_bytes()).decode(),
                })
                await camera.send(photo)
                first = await receive_until(viewer, lambda item: item["type"] == "image_preview")
                await viewer.send(json.dumps({
                    "type": "submit_camera", "capture_id": first["capture_id"],
                }))
                accepted = await receive_until(camera,
                                               lambda item: item["type"] == "camera_submitted")
                self.assertEqual(accepted["request_id"], 1)
                await asyncio.wait_for(started.wait(), 3)
                await camera.send(photo)
                second = await receive_until(viewer, lambda item:
                                             item["type"] == "image_preview" and
                                             item.get("capture_id") != first["capture_id"])
                self.assertEqual(self.state.snapshot()["phase"], "generating")
                self.assertEqual(self.workspace.staged_photo.capture_id, second["capture_id"])
                release.set()
                ready = await receive_until(camera, lambda item:
                                            item.get("phase") == "ready" and
                                            item["request_id"] == 1)
                self.assertEqual(ready["response"], "First answer")
                self.assertEqual(self.workspace.staged_photo.capture_id, second["capture_id"])
                await viewer.send(json.dumps({
                    "type": "submit_camera", "capture_id": second["capture_id"],
                }))
                second_accepted = await receive_until(camera,
                                                      lambda item: item["type"] == "camera_submitted" and
                                                      item["request_id"] == 2)
                self.assertEqual(second_accepted["request_id"], 2)
                second_ready = await receive_until(camera, lambda item:
                                                   item.get("phase") == "ready" and
                                                   item["request_id"] == 2)
                self.assertEqual(second_ready["response"], "Second answer")
                self.assertEqual(self.claude.generate.await_count, 2)
        finally:
            release.set()
            publisher.cancel()
            await asyncio.gather(publisher, return_exceptions=True)

    async def test_staged_camera_does_not_receive_another_clients_answer_status(self):
        publisher = asyncio.create_task(self.app.publish())
        try:
            async with connect(self.url + "?preview=1") as viewer, phone_camera(self.url) as camera:
                await viewer.recv()
                await viewer.recv()  # camera_state
                await viewer.recv()  # camera_presence
                photo = json.dumps({"type": "image", "data": base64.b64encode(image_bytes()).decode()})
                await camera.send(photo)
                staged = json.loads(await asyncio.wait_for(viewer.recv(), 2))
                await viewer.send(photo)  # A direct page upload can still generate an answer.
                while True:
                    message = json.loads(await asyncio.wait_for(viewer.recv(), 2))
                    if message.get("phase") == "ready":
                        break
                with self.assertRaises(TimeoutError):
                    await asyncio.wait_for(camera.recv(), 0.2)
                await viewer.send(json.dumps({
                    "type": "submit_camera", "capture_id": staged["capture_id"],
                }))
                while True:
                    message = json.loads(await asyncio.wait_for(camera.recv(), 2))
                    if message.get("phase") == "ready":
                        break
                self.assertEqual(self.claude.generate.await_count, 2)
        finally:
            publisher.cancel()
            await asyncio.gather(publisher, return_exceptions=True)

    async def test_generating_status_is_published_before_the_provider_finishes(self):
        started = asyncio.Event()
        release = asyncio.Event()

        async def gate(image, prompt):
            started.set()
            await release.wait()
            return "Image answer"

        self.claude.generate.side_effect = gate
        publisher = asyncio.create_task(self.app.publish())
        try:
            async with connect(self.url + "?preview=1") as websocket:
                await websocket.recv()
                await websocket.recv()  # camera_state
                await websocket.send(json.dumps({"type": "image", "data": base64.b64encode(image_bytes()).decode()}))
                while True:
                    message = json.loads(await asyncio.wait_for(websocket.recv(), 2))
                    if message.get("phase") == "generating":
                        break
                self.assertEqual(message["request_id"], 1)
                await asyncio.wait_for(started.wait(), 2)
                release.set()
                while True:
                    message = json.loads(await asyncio.wait_for(websocket.recv(), 2))
                    if message.get("phase") == "ready":
                        break
                self.assertEqual(message["request_id"], 1)
        finally:
            publisher.cancel()
            await asyncio.gather(publisher, return_exceptions=True)

    async def test_malformed_upload_does_not_disconnect_or_call_claude(self):
        async with phone_camera(self.url) as websocket:
            await websocket.send(json.dumps({"type": "image", "data": "%%%"}))
            self.assertEqual(json.loads(await websocket.recv())["type"], "error")
            await websocket.send("[]")
            self.assertEqual(json.loads(await websocket.recv())["type"], "error")
        self.claude.generate.assert_not_called()

    async def test_identical_consecutive_answers_always_publish_completion(self):
        publisher = asyncio.create_task(self.app.publish())
        try:
            async with connect(self.url + "?preview=1") as websocket:
                await websocket.recv()
                await websocket.recv()  # camera_state
                for request_number in range(2):
                    await websocket.send(json.dumps({"type": "image", "data": base64.b64encode(image_bytes()).decode()}))
                    while True:
                        message = json.loads(await asyncio.wait_for(websocket.recv(), 1))
                        if message.get("phase") == "ready":
                            break
                    self.assertEqual(message["response"], "Image answer")
                self.assertEqual(self.claude.generate.await_count, 2)
        finally:
            publisher.cancel()
            await asyncio.gather(publisher, return_exceptions=True)

    async def test_bad_image_reports_error_and_can_retry(self):
        self.assertTrue(self.workspace.submit(b"not an image"))
        await self.workspace.job
        self.assertEqual(self.state.snapshot()["phase"], "error")
        self.assertTrue(self.workspace.submit(image_bytes()))
        await self.workspace.job
        self.assertEqual(self.state.snapshot()["phase"], "ready")

    async def test_timeout_clears_busy_state(self):
        self.claude.generate.side_effect = TimeoutError
        self.workspace.submit(image_bytes())
        await self.workspace.job
        self.assertEqual(self.state.snapshot()["phase"], "error")
        self.assertIn("timed out", self.state.snapshot()["message"])

    async def wait_for_log(self, logs, text):
        for _ in range(100):
            if any(text in line for line in logs.output):
                return
            await asyncio.sleep(0.02)
        self.fail(f"no log line containing {text!r}: {logs.output}")

    async def test_viewer_connection_is_logged_on_open_and_close(self):
        with self.assertLogs("accessible_ai.server", "INFO") as logs:
            async with connect(self.url + "?preview=1") as websocket:
                await websocket.recv()
            await self.wait_for_log(logs, " closed ")
        opened = [line for line in logs.output if " opened " in line]
        closed = [line for line in logs.output if " closed " in line]
        self.assertEqual(len(opened), 1)
        self.assertIn("role=viewer", opened[0])
        self.assertRegex(closed[0], r"connection [0-9a-f]{6} closed role=viewer after \d+\.\ds code=1000")

    async def test_phone_registration_is_logged_without_payloads(self):
        secret_prompt = "PRIVATE-PROMPT-TEXT-123"
        with self.assertLogs("accessible_ai.server", "INFO") as logs:
            async with connect(self.url) as websocket:
                await websocket.recv()
                await websocket.send(json.dumps({"type": "camera_register", "source": "phone"}))
                await self.wait_for_log(logs, "registered as phone")
                await websocket.send(json.dumps({"type": "image", "data": "not-base64!",
                                                 "prompt": secret_prompt}))
                while json.loads(await websocket.recv()).get("type") != "error":
                    pass  # registration first sends stream_control; wait for the rejection
            await self.wait_for_log(logs, " closed ")
        self.assertTrue(any("closed role=phone" in line for line in logs.output))
        self.assertFalse(any(secret_prompt in line or "not-base64" in line for line in logs.output))


class PageCheckFlowTests(unittest.IsolatedAsyncioTestCase):
    RESULT = PageCheck(
        ok=True, corners=((0.1, 0.1), (0.9, 0.1), (0.9, 0.9), (0.1, 0.9)),
        visible=(True, True, True, True), inferred=False, content_fraction=1.0,
        content_corners=None, cut_text=False)

    async def asyncSetUp(self):
        self.gates = []   # one threading.Event per checker call; a missing gate means "no wait"
        self.calls = 0
        self.fail = False
        self.claude = AsyncMock()
        self.claude.generate.return_value = "Image answer"
        self.app = Application(ResponseState(), self.claude, page_checker=self.checker)
        self.workspace = self.app.workspace("owner")
        self.server = await serve(self.app.connection, "127.0.0.1", 0,
                                  process_request=self.app.http_request)
        self.url = f"ws://127.0.0.1:{self.server.sockets[0].getsockname()[1]}/ws"

    def checker(self, image):
        index = self.calls
        self.calls += 1
        if self.fail:
            raise RuntimeError("boom")
        if index < len(self.gates):
            self.gates[index].wait(5)
        return self.RESULT

    async def asyncTearDown(self):
        for gate in self.gates:
            gate.set()
        await asyncio.gather(*self.workspace.page_check_tasks, return_exceptions=True)
        self.server.close()
        await self.server.wait_closed()
        if self.workspace.job:
            await self.workspace.job

    async def next_of(self, websocket, kind):
        while True:
            message = json.loads(await asyncio.wait_for(websocket.recv(), 3))
            if message["type"] == kind:
                return message

    def photo(self):
        return json.dumps({"type": "image", "data": base64.b64encode(image_bytes()).decode()})

    async def test_preview_is_sent_before_the_check_finishes(self):
        gate = threading.Event()
        self.gates.append(gate)
        async with connect(self.url + "?preview=1") as viewer, phone_camera(self.url) as camera:
            await viewer.recv()
            await viewer.recv()  # camera_state
            await camera.send(self.photo())
            preview = await self.next_of(viewer, "image_preview")
            self.assertTrue(preview["staged"])
            self.assertIsNone(self.workspace.staged_photo.page)
            gate.set()
            result = await self.next_of(viewer, "page_check")
            self.assertEqual(result["capture_id"], preview["capture_id"])
            self.assertTrue(result["ok"])
            self.assertEqual(len(result["corners"]), 4)
            self.assertEqual(json.loads(json.dumps(self.workspace.staged_photo.page)), result)

    async def test_reconnecting_viewer_receives_the_stored_result(self):
        async with connect(self.url + "?preview=1") as first, phone_camera(self.url) as camera:
            await first.recv()
            await first.recv()
            await camera.send(self.photo())
            await self.next_of(first, "page_check")
            async with connect(self.url + "?preview=1") as second:
                kinds = [json.loads(await asyncio.wait_for(second.recv(), 3))["type"]
                         for _ in range(4)]
        self.assertEqual(kinds, ["status", "camera_state", "image_preview", "page_check"])

    async def test_late_result_for_a_replaced_photo_is_dropped(self):
        first_gate = threading.Event()
        self.gates.append(first_gate)
        async with connect(self.url + "?preview=1") as viewer, phone_camera(self.url) as camera:
            await viewer.recv()
            await viewer.recv()
            await camera.send(self.photo())
            first = await self.next_of(viewer, "image_preview")
            for _ in range(300):  # wait until the first (blocked) check has started
                if self.calls >= 1:
                    break
                await asyncio.sleep(0.01)
            await camera.send(self.photo())
            second = await self.next_of(viewer, "image_preview")
            self.assertNotEqual(first["capture_id"], second["capture_id"])
            result = await self.next_of(viewer, "page_check")
            self.assertEqual(result["capture_id"], second["capture_id"])
            first_gate.set()
            await asyncio.gather(*self.workspace.page_check_tasks)
            with self.assertRaises(asyncio.TimeoutError):
                await asyncio.wait_for(self.next_of(viewer, "page_check"), 0.3)

    async def test_failed_check_reports_no_result_and_leaves_staging_intact(self):
        self.fail = True
        async with connect(self.url + "?preview=1") as viewer, phone_camera(self.url) as camera:
            await viewer.recv()
            await viewer.recv()
            with self.assertLogs("accessible_ai.server", level="WARNING") as logs:
                await camera.send(self.photo())
                result = await self.next_of(viewer, "page_check")
            self.assertEqual(logs.output, ["WARNING:accessible_ai.server:Page check failed"])
            self.assertIsNone(result["ok"])
            self.assertIsNone(result["corners"])
            self.assertIsNotNone(self.workspace.staged_photo)
            await viewer.send(json.dumps({"type": "submit_camera",
                                          "capture_id": result["capture_id"]}))
            accepted = await self.next_of(camera, "camera_submitted")
            self.assertEqual(accepted["request_id"], 1)

    async def test_no_checker_means_no_page_check_message(self):
        self.app.page_checker = None
        async with connect(self.url + "?preview=1") as viewer, phone_camera(self.url) as camera:
            await viewer.recv()
            await viewer.recv()
            await camera.send(self.photo())
            await self.next_of(viewer, "image_preview")
            with self.assertRaises(asyncio.TimeoutError):
                await asyncio.wait_for(self.next_of(viewer, "page_check"), 0.3)


class LiveOutlineTests(unittest.IsolatedAsyncioTestCase):
    CORNERS = ((0.1, 0.1), (0.9, 0.1), (0.9, 0.9), (0.1, 0.9))

    async def asyncSetUp(self):
        self.calls = []
        self.gate = None
        self.result = self.CORNERS
        self.app = Application(ResponseState(), AsyncMock(), live_checker=self.checker)
        self.workspace = self.app.workspace("owner")
        self.server = await serve(self.app.connection, "127.0.0.1", 0,
                                  process_request=self.app.http_request)
        self.url = f"ws://127.0.0.1:{self.server.sockets[0].getsockname()[1]}/ws"
        jpeg = BytesIO()
        Image.new("RGB", (160, 120), "white").save(jpeg, "JPEG")
        self.frame = json.dumps({"type": "stream_frame",
                                 "data": base64.b64encode(jpeg.getvalue()).decode()})

    def checker(self, data):
        self.calls.append(data)
        if self.gate is not None:
            self.gate.wait(5)
        return self.result

    async def asyncTearDown(self):
        if self.gate is not None:
            self.gate.set()
        await asyncio.gather(*self.workspace.page_check_tasks, return_exceptions=True)
        self.server.close()
        await self.server.wait_closed()

    async def next_of(self, websocket, kind):
        while True:
            message = json.loads(await asyncio.wait_for(websocket.recv(), 3))
            if message["type"] == kind:
                return message

    async def open_pair(self, viewer, camera, source="phone"):
        await viewer.recv()  # status
        await viewer.recv()  # camera_state
        await viewer.send(json.dumps({"type": "stream_subscribe", "enabled": True,
                                      "source": source}))
        await self.next_of(camera, "stream_control")

    async def test_stream_frame_is_followed_by_the_page_outline(self):
        async with connect(self.url + "?preview=1") as viewer, phone_camera(self.url) as camera:
            await self.open_pair(viewer, camera)
            await camera.send(self.frame)
            self.assertEqual((await self.next_of(viewer, "stream_frame"))["type"], "stream_frame")
            live = await self.next_of(viewer, "page_live")
            self.assertEqual(live["source"], "phone")
            self.assertEqual(live["corners"], [list(point) for point in self.CORNERS])
            self.assertEqual(len(self.calls), 1)

    async def test_no_page_reports_null_corners(self):
        self.result = None
        async with connect(self.url + "?preview=1") as viewer, phone_camera(self.url) as camera:
            await self.open_pair(viewer, camera)
            await camera.send(self.frame)
            live = await self.next_of(viewer, "page_live")
            self.assertIsNone(live["corners"])

    async def test_frames_are_skipped_while_a_check_is_running(self):
        self.gate = threading.Event()
        async with connect(self.url + "?preview=1") as viewer, phone_camera(self.url) as camera:
            await self.open_pair(viewer, camera)
            await camera.send(self.frame)
            await self.next_of(viewer, "stream_frame")
            for _ in range(300):
                if self.calls:
                    break
                await asyncio.sleep(0.01)
            await camera.send(self.frame)
            await self.next_of(viewer, "stream_frame")  # still forwarded
            self.assertEqual(len(self.calls), 1)
            self.gate.set()
            await self.next_of(viewer, "page_live")
            await asyncio.gather(*self.workspace.page_check_tasks)
            await camera.send(self.frame)
            await self.next_of(viewer, "page_live")
            self.assertEqual(len(self.calls), 2)

    async def test_failing_checker_reports_no_page_and_keeps_streaming(self):
        def failing(data):
            raise RuntimeError("boom")
        self.app.live_checker = failing
        async with connect(self.url + "?preview=1") as viewer, phone_camera(self.url) as camera:
            await self.open_pair(viewer, camera)
            with self.assertLogs("accessible_ai.server", level="WARNING") as logs:
                await camera.send(self.frame)
                live = await self.next_of(viewer, "page_live")
            self.assertEqual(logs.output, ["WARNING:accessible_ai.server:Live page check failed"])
            self.assertIsNone(live["corners"])

    async def test_probe_frame_gets_the_outline_for_that_viewer_only(self):
        async with connect(self.url + "?preview=1") as viewer, \
                connect(self.url + "?preview=1") as other, phone_camera(self.url) as camera:
            await viewer.recv()
            await viewer.recv()
            await other.recv()
            await other.recv()
            await viewer.send(json.dumps({"type": "page_probe",
                                          "data": json.loads(self.frame)["data"]}))
            live = await self.next_of(viewer, "page_live")
            self.assertEqual(live["source"], "device")
            self.assertEqual(live["corners"], [list(point) for point in self.CORNERS])
            with self.assertRaises(asyncio.TimeoutError):
                await asyncio.wait_for(self.next_of(other, "page_live"), 0.3)

    async def test_camera_cannot_send_probe_frames_and_bad_frames_are_rejected(self):
        async with connect(self.url + "?preview=1") as viewer, phone_camera(self.url) as camera:
            await viewer.recv()
            await viewer.recv()
            await camera.send(json.dumps({"type": "page_probe", "data": "AAAA"}))
            self.assertEqual((await self.next_of(camera, "error"))["type"], "error")
            await viewer.send(json.dumps({"type": "page_probe", "data": "AAAA"}))
            self.assertEqual((await self.next_of(viewer, "error"))["type"], "error")
            self.assertEqual(self.calls, [])

    async def test_no_checker_means_no_outline_message(self):
        self.app.live_checker = None
        async with connect(self.url + "?preview=1") as viewer, phone_camera(self.url) as camera:
            await self.open_pair(viewer, camera)
            await camera.send(self.frame)
            await self.next_of(viewer, "stream_frame")
            with self.assertRaises(asyncio.TimeoutError):
                await asyncio.wait_for(self.next_of(viewer, "page_live"), 0.3)


class AuthenticatedServerTests(unittest.IsolatedAsyncioTestCase):
    TOKEN = "correct-token-1234"

    async def asyncSetUp(self):
        self.provider = AsyncMock()
        self.provider.generate.return_value = "Image answer"
        self.state = ResponseState()
        self.app = Application(self.state, self.provider, token=self.TOKEN)
        self.workspace = self.app.workspace("owner")
        self.server = await serve(self.app.connection, "127.0.0.1", 0,
                                  process_request=self.app.http_request)
        self.port = self.server.sockets[0].getsockname()[1]
        self.url = f"ws://127.0.0.1:{self.port}/ws"

    async def asyncTearDown(self):
        self.server.close()
        await self.server.wait_closed()
        if self.workspace.job:
            await self.workspace.job

    async def test_missing_token_is_rejected(self):
        with self.assertRaises(InvalidStatus) as raised:
            async with connect(self.url):
                pass
        self.assertEqual(raised.exception.response.status_code, 401)

    async def test_wrong_token_is_rejected(self):
        with self.assertRaises(InvalidStatus) as raised:
            async with connect(self.url + "?token=wrong-token-1234"):
                pass
        self.assertEqual(raised.exception.response.status_code, 401)

    async def test_query_token_is_accepted(self):
        async with connect(self.url + "?token=" + self.TOKEN) as websocket:
            self.assertEqual(json.loads(await websocket.recv())["phase"], "idle")

    async def test_bearer_token_is_accepted(self):
        async with connect(
            self.url,
            additional_headers={"Authorization": "Bearer " + self.TOKEN},
        ) as websocket:
            self.assertEqual(json.loads(await websocket.recv())["phase"], "idle")

    async def test_page_with_token_query_is_served(self):
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"http://127.0.0.1:{self.port}/?token={self.TOKEN}"
            )
            self.assertEqual(response.status_code, 200)


class ImageTests(unittest.TestCase):
    def test_preview_preserves_qxga_resolution(self):
        source = BytesIO()
        Image.new("RGB", (2048, 1536), "white").save(source, "PNG")
        result = preview_jpeg(normalize_image(source.getvalue()))
        with Image.open(BytesIO(result)) as image:
            self.assertEqual(image.format, "JPEG")
            self.assertEqual(image.size, (2048, 1536))
            self.assertFalse(image.info.get("exif"))

    def test_image_normalizes_and_strips_metadata(self):
        result = normalize_image(image_bytes())
        with Image.open(BytesIO(result)) as image:
            self.assertEqual(image.format, "PNG")
            self.assertEqual(image.size, (8, 8))

    def test_oversized_data_rejected(self):
        with self.assertRaisesRegex(ValueError, "10 MB"):
            normalize_image(b"x" * (10 * 1024 * 1024 + 1))
