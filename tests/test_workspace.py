import asyncio
import base64
from io import BytesIO
import json
import tempfile
import threading
import unittest
from unittest.mock import AsyncMock

from PIL import Image
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from accessible_ai.photos import PhotoStore
from accessible_ai.server import Application, BUSY, MAX_AI_REQUESTS, MAX_LIVE_CHECKS
from accessible_ai.state import ResponseState


def png_base64():
    output = BytesIO()
    Image.new("RGB", (8, 8), "white").save(output, "PNG")
    return base64.b64encode(output.getvalue()).decode()


class WorkspaceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.provider = AsyncMock()
        self.provider.generate.return_value = "answer"
        self.app = Application(ResponseState(), self.provider)
        self.workspace = self.app.workspace("owner")

    async def test_legacy_application_owns_one_owner_workspace(self):
        self.assertIs(self.app.owner, self.workspace)
        self.assertIs(self.workspace.state, self.app.owner.state)
        with self.assertRaises(KeyError):
            self.app.workspace("someone-else")

    async def test_global_limit_returns_busy_instead_of_queueing(self):
        for _ in range(MAX_AI_REQUESTS):
            self.assertTrue(self.app.reserve_ai_slot())
        with self.assertRaises(ValueError) as caught:
            self.workspace.begin_request()
        self.assertEqual(str(caught.exception), BUSY)
        self.assertFalse(self.workspace.state.snapshot()["phase"] == "generating")
        self.app.release_ai_slot()
        self.assertTrue(self.workspace.begin_request())

    async def test_a_second_request_in_the_same_workspace_is_refused_and_frees_its_slot(self):
        self.assertTrue(self.workspace.begin_request())
        before = self.app.ai_running
        self.assertFalse(self.workspace.begin_request())
        self.assertEqual(self.app.ai_running, before)

    async def test_a_finished_request_releases_its_slot(self):
        self.assertTrue(self.workspace.submit(b"not an image"))
        await self.workspace.job
        self.assertEqual(self.app.ai_running, 0)

    async def test_non_owner_cannot_use_whatsapp(self):
        other = self.app.add_workspace_for_tests("u1")
        other.schedule_whatsapp("answer", b"png")  # must be a silent no-op
        self.assertEqual(len(other.whatsapp_tasks), 0)

    async def test_live_checks_are_limited_across_workspaces(self):
        release = threading.Event()
        calls = []

        def checker(frame):
            calls.append(frame)
            release.wait(5)
            return None

        self.app.live_checker = checker
        workspaces = [self.workspace] + [self.app.add_workspace_for_tests(f"u{i}") for i in range(2)]
        for workspace in workspaces:
            workspace.start_live_check(b"frame", "phone", lambda: [])
        self.assertEqual(self.app.live_running, MAX_LIVE_CHECKS)
        self.assertEqual(len(workspaces[2].live_busy), 0)  # the third frame was dropped
        release.set()
        for workspace in workspaces:
            await asyncio.gather(*workspace.page_check_tasks)
        self.assertEqual(self.app.live_running, 0)
        self.assertEqual(len(calls), MAX_LIVE_CHECKS)


class WorkspaceSocketTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.app = Application(ResponseState(), AsyncMock(), photos=PhotoStore(self.directory.name))
        self.server = await serve(self.app.connection, "127.0.0.1", 0,
                                  process_request=self.app.http_request)
        port = self.server.sockets[0].getsockname()[1]
        self.url = f"ws://127.0.0.1:{port}/ws"

    async def asyncTearDown(self):
        self.server.close()
        await self.server.wait_closed()
        self.directory.cleanup()

    async def register(self, socket):
        await socket.recv()  # status
        await socket.send(json.dumps({"type": "camera_register", "source": "phone"}))
        self.assertEqual(json.loads(await socket.recv())["type"], "stream_control")

    async def test_capture_request_goes_to_the_most_recent_phone(self):
        async with connect(self.url) as first, connect(self.url) as second, \
                connect(self.url + "?preview=1") as viewer:
            await self.register(first)
            await self.register(second)
            await viewer.send(json.dumps({"type": "capture_request", "source": "phone"}))
            while True:
                message = json.loads(await asyncio.wait_for(second.recv(), 2))
                if message["type"] == "capture_request":
                    break
            with self.assertRaises(TimeoutError):
                while json.loads(await asyncio.wait_for(first.recv(), 0.3))["type"] != "capture_request":
                    pass

    async def test_viewer_can_add_a_gallery_photo(self):
        async with connect(self.url + "?preview=1") as viewer:
            await viewer.send(json.dumps({"type": "capture_photo", "data": png_base64()}))
            kinds = []
            while "gallery_captured" not in kinds:
                kinds.append(json.loads(await asyncio.wait_for(viewer.recv(), 2))["type"])
            self.assertEqual(len(self.app.owner.photos.list()), 1)

    async def test_unregistered_non_viewer_cannot_add_a_gallery_photo(self):
        async with connect(self.url) as camera:
            await camera.recv()
            await camera.send(json.dumps({"type": "capture_photo", "data": png_base64()}))
            reply = json.loads(await camera.recv())
            self.assertEqual(reply["message"], "Register as the phone camera first.")
