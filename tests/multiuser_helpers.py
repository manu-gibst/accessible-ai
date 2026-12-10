"""Shared fixtures for the multi-user tests: a hosted Application with a real AccountStore."""

import asyncio
import base64
from contextlib import AsyncExitStack
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock

from PIL import Image
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from accessible_ai.accounts import AccountStore
from accessible_ai.knowledge import KnowledgeBase
from accessible_ai.photos import PhotoStore
from accessible_ai.server import Application
from accessible_ai.state import ResponseState
from accessible_ai.workspace import Workspace

ORIGIN = "https://manu.example"
MASTER = "m" * 43


def image_bytes():
    output = BytesIO()
    Image.new("RGB", (8, 8), "white").save(output, "PNG")
    return output.getvalue()


def png_b64():
    return base64.b64encode(image_bytes()).decode("ascii")


async def next_message(websocket, kind, timeout=3):
    """The next message of this type; other messages are skipped."""
    async with asyncio.timeout(timeout):
        while True:
            message = json.loads(await websocket.recv())
            if message.get("type") == kind:
                return message


async def assert_silence(websocket, seconds=0.4):
    try:
        message = await asyncio.wait_for(websocket.recv(), seconds)
    except TimeoutError:
        return
    raise AssertionError(f"Unexpected message: {message[:80]}")


def cookie_secret(header):
    return header.split(";")[0].split("=", 1)[1]


class HostedCase(unittest.IsolatedAsyncioTestCase):
    """An Application in hosted mode on a random port, with people A and B."""

    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.accounts = AccountStore(self.root / "accounts.db")
        self.addCleanup(self.accounts.close)
        self.release = asyncio.Event()
        self.started = []
        self.provider = AsyncMock()

        async def answer(image, prompt, *knowledge):
            self.started.append(prompt)
            await self.release.wait()
            return "Image answer"

        self.provider.generate.side_effect = answer

        def build(user_id):
            base = self.root / "users" / user_id
            return Workspace(self.app, user_id, ResponseState(), PhotoStore(base / "photos"),
                             KnowledgeBase(base / "knowledge.json"))

        owner = self.root / "users" / "owner"
        self.app = Application(
            ResponseState(), self.provider, token=MASTER,
            photos=PhotoStore(owner / "photos"), knowledge=KnowledgeBase(owner / "knowledge.json"),
            accounts=self.accounts, workspace_factory=build, public_url=ORIGIN + "/",
            data_dir=self.root)
        self.server = await serve(self.app.connection, "127.0.0.1", 0,
                                  process_request=self.app.http_request,
                                  process_response=self.app.http_response)
        self.port = self.server.sockets[0].getsockname()[1]
        self.base = f"ws://127.0.0.1:{self.port}/ws"
        self.stack = AsyncExitStack()
        self.a = self.accounts.create_user("Amina")
        self.b = self.accounts.create_user("Ben")
        self.secret_a = await self.join(self.a)
        self.secret_b = await self.join(self.b)
        self.cam_a = await self.join(self.a, pairing=True)  # camera-phone devices
        self.cam_b = await self.join(self.b, pairing=True)
        self.workspace_a = self.app.workspace(self.a["id"])
        self.workspace_b = self.app.workspace(self.b["id"])

    async def asyncTearDown(self):
        self.release.set()
        await self.stack.aclose()
        for workspace in list(self.app.workspaces.values()):
            if workspace.job:
                await asyncio.gather(workspace.job, return_exceptions=True)
        self.server.close()
        await self.server.wait_closed()

    async def join(self, person, pairing=False):
        """Redeem a fresh invite (or pairing code) over the websocket; returns the device secret."""
        code = (self.accounts.new_pairing if pairing else self.accounts.new_invite)(person["id"])
        async with connect(f"{self.base}?join={code}") as websocket:
            await websocket.recv()
            return cookie_secret(websocket.response.headers["Set-Cookie"])

    def headers(self, secret):
        return {"Cookie": f"__Host-aai={secret}", "Origin": ORIGIN}

    async def viewer(self, secret):
        websocket = await self.stack.enter_async_context(
            connect(f"{self.base}?preview=1", additional_headers=self.headers(secret)))
        await next_message(websocket, "camera_state")
        return websocket

    async def phone(self, secret):
        websocket = await self.stack.enter_async_context(
            connect(self.base, additional_headers=self.headers(secret)))
        await next_message(websocket, "status")
        await websocket.send(json.dumps({"type": "camera_register", "source": "phone"}))
        await next_message(websocket, "stream_control")
        return websocket

    async def camera_secret(self, person):
        return await self.join(person, pairing=True)
