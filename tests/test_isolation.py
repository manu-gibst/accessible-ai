import asyncio
import base64
import json
import unittest
from unittest.mock import AsyncMock

import httpx
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve
from websockets.exceptions import InvalidStatus

from accessible_ai.images import normalize_image
from accessible_ai.server import Application
from accessible_ai.state import ResponseState

from multiuser_helpers import (HostedCase, MASTER, ORIGIN, assert_silence, cookie_secret,
                               image_bytes, next_message, png_b64)
from test_knowledge import pack_for, slide_pdf


class IsolationTests(HostedCase):
    async def test_b_never_sees_a_photos_or_broadcasts(self):
        a_viewer = await self.viewer(self.secret_a)
        b_viewer = await self.viewer(self.secret_b)
        a_phone = await self.phone(self.cam_a)
        await a_phone.send(json.dumps({"type": "image", "data": png_b64()}))
        await next_message(a_viewer, "image_preview")  # A sees the staged photo
        await assert_silence(b_viewer)  # B receives nothing

    async def test_b_cannot_list_fetch_remove_or_send_a_photo(self):
        photo = self.workspace_a.photos.add(normalize_image(image_bytes()))
        b = await self.viewer(self.secret_b)
        await b.send(json.dumps({"type": "gallery_list"}))
        self.assertEqual((await next_message(b, "gallery_list"))["photos"], [])
        for kind in ("gallery_get", "gallery_remove", "gallery_finish"):
            await b.send(json.dumps({"type": kind, "id": photo["id"]}))
            self.assertEqual((await next_message(b, "error"))["type"], "error")
        await b.send(json.dumps({"type": "gallery_like", "ids": [photo["id"]], "prompt": ""}))
        self.assertEqual((await next_message(b, "error"))["type"], "error")
        self.assertEqual(self.workspace_a.photos.get(photo["id"])["state"], "Pending")
        a = await self.viewer(self.secret_a)
        await a.send(json.dumps({"type": "gallery_list"}))
        self.assertEqual(len((await next_message(a, "gallery_list"))["photos"]), 1)

    async def test_knowledge_bases_are_separate(self):
        a = await self.viewer(self.secret_a)
        b = await self.viewer(self.secret_b)
        document = base64.b64encode(b"Only Amina knows this fact.").decode("ascii")
        await a.send(json.dumps({"type": "knowledge_replace",
                                 "files": [{"name": "notes.txt", "data": document}]}))
        self.assertEqual((await next_message(a, "knowledge_status"))["documents"], ["notes.txt"])
        await b.send(json.dumps({"type": "knowledge_status"}))
        status = await next_message(b, "knowledge_status")
        self.assertEqual(status["documents"], [])
        self.assertEqual(status["excerpts"], 0)
        self.assertEqual(self.workspace_b.knowledge.status()["documents"], [])

    async def test_knowledge_pack_upload_is_private_to_the_uploader(self):
        raw = slide_pdf()
        a = await self.viewer(self.secret_a)
        b = await self.viewer(self.secret_b)
        await a.send(json.dumps({"type": "knowledge_begin"}))
        await next_message(a, "knowledge_ack")
        for name, content in (("Uni/knowledge-pack.json", pack_for(raw)), ("Uni/COMP/l4.pdf", raw)):
            await a.send(json.dumps({"type": "knowledge_file_begin", "name": name}))
            await next_message(a, "knowledge_ack")
            await a.send(json.dumps({"type": "knowledge_chunk",
                                     "data": base64.b64encode(content).decode("ascii")}))
            await next_message(a, "knowledge_ack")
            await a.send(json.dumps({"type": "knowledge_file_end"}))
            await next_message(a, "knowledge_ack")
        await a.send(json.dumps({"type": "knowledge_commit"}))
        await next_message(a, "knowledge_progress")
        self.assertEqual((await next_message(a, "knowledge_status"))["slides"], 2)
        await b.send(json.dumps({"type": "knowledge_status"}))
        self.assertEqual((await next_message(b, "knowledge_status"))["documents"], [])

    async def test_cancelled_or_abandoned_upload_leaves_no_spool_behind(self):
        folder = self.root / "users" / self.a["id"]
        spools = lambda: list(folder.glob(".knowledge-upload-*"))

        async def half_upload(websocket):
            await websocket.send(json.dumps({"type": "knowledge_begin"}))
            await next_message(websocket, "knowledge_ack")
            await websocket.send(json.dumps({"type": "knowledge_file_begin", "name": "Uni/l4.pdf"}))
            await next_message(websocket, "knowledge_ack")
            await websocket.send(json.dumps({"type": "knowledge_chunk",
                                             "data": base64.b64encode(slide_pdf()).decode("ascii")}))
            await next_message(websocket, "knowledge_ack")
            await websocket.send(json.dumps({"type": "knowledge_file_end"}))
            await next_message(websocket, "knowledge_ack")
            self.assertEqual(len(spools()), 1)

        a = await self.viewer(self.secret_a)
        await half_upload(a)
        await a.send(json.dumps({"type": "knowledge_cancel"}))
        await next_message(a, "knowledge_ack")
        self.assertEqual(spools(), [])
        await half_upload(a)
        await half_upload(a)  # a new begin drops the unfinished upload
        await a.close()
        for _ in range(100):
            if not spools():
                break
            await asyncio.sleep(0.02)
        self.assertEqual(spools(), [])

    async def test_capture_request_goes_only_to_the_same_persons_phone(self):
        a_viewer = await self.viewer(self.secret_a)
        a_first = await self.phone(self.cam_a)
        a_second = await self.phone(self.cam_a)  # the most recent phone is the target
        b_phone = await self.phone(self.cam_b)
        await a_viewer.send(json.dumps({"type": "capture_request", "source": "phone"}))
        self.assertEqual((await next_message(a_second, "capture_request"))["type"], "capture_request")
        await assert_silence(a_first)
        await assert_silence(b_phone)

    async def test_each_person_has_their_own_status_and_ai_slot(self):
        a = await self.viewer(self.secret_a)
        b = await self.viewer(self.secret_b)
        await a.send(json.dumps({"type": "image", "data": png_b64(), "prompt": "a"}))
        await next_message(a, "status")
        while self.workspace_a.state.snapshot()["phase"] != "generating":
            await asyncio.sleep(0.01)
        self.assertEqual(self.workspace_b.state.snapshot()["phase"], "idle")
        # B starts a request while A's is still running.
        await b.send(json.dumps({"type": "image", "data": png_b64(), "prompt": "b"}))
        for _ in range(200):
            if len(self.started) == 2:
                break
            await asyncio.sleep(0.01)
        self.assertEqual(sorted(self.started), ["a", "b"])
        self.assertEqual(self.app.ai_running, 2)
        self.release.set()
        for workspace in (self.workspace_a, self.workspace_b):
            await workspace.job
        self.assertEqual(self.accounts.usage(self.a["id"]), (1, 1))
        self.assertEqual(self.accounts.usage(self.b["id"]), (1, 1))
        self.assertEqual(self.app.ai_running, 0)


class HandshakeTests(HostedCase):
    async def status_of(self, url, headers=None):
        with self.assertRaises(InvalidStatus) as caught:
            async with connect(url, additional_headers=headers):
                pass
        return caught.exception.response.status_code

    async def test_missing_unknown_or_revoked_cookie_is_401(self):
        self.assertEqual(await self.status_of(self.base + "?preview=1"), 401)
        self.assertEqual(await self.status_of(
            self.base + "?preview=1", self.headers("not-a-real-secret")), 401)
        self.assertEqual(await self.status_of(
            self.base + "?preview=1", {"Cookie": "garbage;;; =", "Origin": ORIGIN}), 401)
        device = self.accounts.authenticate(self.secret_a)
        self.accounts.revoke_device(device.id)
        self.assertEqual(await self.status_of(
            self.base + "?preview=1", self.headers(self.secret_a)), 401)
        self.assertEqual(await self.status_of(
            self.base + "?preview=1&token=" + "x" * 43), 401)

    async def test_cookie_without_origin_or_with_wrong_origin_is_403(self):
        cookie = {"Cookie": f"__Host-aai={self.secret_a}"}
        self.assertEqual(await self.status_of(self.base + "?preview=1", cookie), 403)
        self.assertEqual(await self.status_of(
            self.base + "?preview=1", {**cookie, "Origin": "https://evil.example"}), 403)
        self.assertEqual(await self.status_of(
            self.base + "?preview=1", {**cookie, "Origin": ORIGIN + ".evil.example"}), 403)

    async def test_viewer_cookie_needs_preview_and_camera_cookie_forbids_it(self):
        self.assertEqual(await self.status_of(self.base, self.headers(self.secret_a)), 403)
        self.assertEqual(await self.status_of(
            self.base + "?preview=1", self.headers(self.cam_a)), 403)
        viewer = await self.viewer(self.secret_a)
        self.assertIsNotNone(viewer)
        phone = await self.phone(self.cam_a)
        self.assertIsNotNone(phone)

    async def test_master_token_still_works_without_origin(self):
        async with connect(f"{self.base}?preview=1&token={MASTER}") as viewer:
            self.assertEqual(json.loads(await viewer.recv())["type"], "status")
        async with connect(f"{self.base}?token={MASTER}") as camera:
            self.assertEqual(json.loads(await camera.recv())["type"], "status")

    async def test_invite_redeems_over_websocket_and_sets_cookie_attributes(self):
        invite = self.accounts.new_invite(self.a["id"])
        async with connect(f"{self.base}?join={invite}") as ws:
            self.assertEqual(json.loads(await ws.recv()), {"type": "joined", "role": "viewer"})
            cookie = ws.response.headers["Set-Cookie"]
            await ws.wait_closed()
            self.assertEqual(ws.close_code, 1000)
        for part in ("__Host-aai=", "Secure", "HttpOnly", "SameSite=Strict", "Path=/", "Max-Age="):
            self.assertIn(part, cookie)
        device = self.accounts.authenticate(cookie_secret(cookie))
        self.assertEqual((device.user_id, device.role), (self.a["id"], "viewer"))
        async with connect(f"{self.base}?join={invite}") as again:  # the invite stays valid
            self.assertEqual(json.loads(await again.recv()), {"type": "joined", "role": "viewer"})
        self.accounts.new_invite(self.a["id"])  # replaces it
        self.assertEqual(await self.status_of(f"{self.base}?join={invite}"), 410)
        with self.assertRaises(InvalidStatus) as caught:
            async with connect(f"{self.base}?join={invite}"):
                pass
        self.assertEqual(caught.exception.response.body, b"This link no longer works.\n")

    async def test_a_plain_get_of_the_join_page_does_not_consume_the_invite(self):
        invite = self.accounts.new_invite(self.a["id"])
        pair = self.accounts.new_pairing(self.a["id"])
        async with httpx.AsyncClient() as client:
            page = await client.get(f"http://127.0.0.1:{self.port}/join/{invite}")
            paired = await client.get(f"http://127.0.0.1:{self.port}/pair/{pair}")
        self.assertEqual(page.status_code, 200)
        self.assertEqual(paired.status_code, 200)
        self.assertEqual(page.headers["Cache-Control"], "no-store")
        self.assertIn("Content-Security-Policy", page.headers)
        self.accounts.redeem(invite)  # still valid
        self.accounts.redeem(pair)

    async def test_revoking_a_device_closes_its_live_socket_with_1008(self):
        viewer = await self.viewer(self.secret_a)
        other = await self.viewer(self.secret_b)
        device = self.accounts.authenticate(self.secret_a)
        self.accounts.revoke_device(device.id)
        await self.app.close_device(device.id)
        await asyncio.wait_for(viewer.wait_closed(), 3)
        self.assertEqual(viewer.close_code, 1008)
        self.assertEqual(viewer.close_reason, "Access was removed.")
        self.assertEqual(self.app.device_sockets.get(device.id), None)
        await assert_silence(other)  # B's socket is untouched
        self.assertIsNone(other.close_code)

    async def test_share_link_works_for_every_persons_photos_without_credentials(self):
        tokens = {}
        for name, workspace in (("a", self.workspace_a), ("b", self.workspace_b),
                                ("owner", self.app.owner)):
            photo = workspace.photos.add(normalize_image(image_bytes()))
            done = workspace.photos.complete_ai(photo["id"], f"answer of {name}")
            tokens[name] = done["share_token"]
        async with httpx.AsyncClient() as client:
            for name, token in tokens.items():
                page = await client.get(f"http://127.0.0.1:{self.port}/share/{token}")
                self.assertEqual(page.status_code, 200)
                self.assertIn(f"answer of {name}", page.text)
                image = await client.get(f"http://127.0.0.1:{self.port}/share/{token}/image")
                self.assertEqual(image.status_code, 200)
                self.assertEqual(image.headers["Content-Type"], "image/jpeg")
            missing = await client.get(f"http://127.0.0.1:{self.port}/share/{'z' * 43}")
            self.assertEqual(missing.status_code, 404)

    async def test_pairing_request_returns_a_link_that_makes_a_camera_device(self):
        viewer = await self.viewer(self.secret_a)
        await viewer.send(json.dumps({"type": "pairing_request"}))
        link = await next_message(viewer, "pairing_link")
        self.assertEqual(link["expires_in"], 600)
        self.assertTrue(link["path"].startswith("/pair/"))
        code = link["path"].removeprefix("/pair/")
        async with connect(f"{self.base}?join={code}") as ws:
            self.assertEqual(json.loads(await ws.recv()), {"type": "joined", "role": "camera"})
            secret = cookie_secret(ws.response.headers["Set-Cookie"])
        device = self.accounts.authenticate(secret)
        self.assertEqual((device.user_id, device.role), (self.a["id"], "camera"))
        phone = await self.phone(secret)
        await phone.send(json.dumps({"type": "capture_photo", "data": png_b64()}))
        await next_message(phone, "gallery_captured")
        self.assertEqual(len(self.workspace_a.photos.list()), 1)
        self.assertEqual(self.workspace_b.photos.list(), [])
        await next_message(viewer, "gallery_list")

    async def test_a_camera_socket_cannot_ask_for_pairing(self):
        phone = await self.phone(self.cam_a)
        await phone.send(json.dumps({"type": "pairing_request"}))
        self.assertEqual((await next_message(phone, "error"))["type"], "error")

    async def test_messages_cannot_name_another_person(self):
        photo = self.workspace_a.photos.add(normalize_image(image_bytes()))
        b = await self.viewer(self.secret_b)
        await b.send(json.dumps({"type": "gallery_get", "id": photo["id"],
                                 "user_id": self.a["id"]}))
        self.assertEqual((await next_message(b, "error"))["type"], "error")


class LegacyModeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.app = Application(ResponseState(), AsyncMock(), token="legacy-token-1234")
        self.server = await serve(self.app.connection, "127.0.0.1", 0,
                                  process_request=self.app.http_request,
                                  process_response=self.app.http_response)
        self.url = f"ws://127.0.0.1:{self.server.sockets[0].getsockname()[1]}/ws"

    async def asyncTearDown(self):
        self.server.close()
        await self.server.wait_closed()

    async def test_pairing_needs_the_hosted_server_and_join_is_not_available(self):
        async with connect(f"{self.url}?preview=1&token=legacy-token-1234") as viewer:
            await next_message(viewer, "camera_state")
            await viewer.send(json.dumps({"type": "pairing_request"}))
            error = await next_message(viewer, "error")
            self.assertEqual(error["message"], "Pairing needs the hosted server.")
        with self.assertRaises(InvalidStatus) as caught:
            async with connect(f"{self.url}?join=abc"):
                pass
        self.assertEqual(caught.exception.response.status_code, 401)

    async def test_record_answer_is_a_no_op_without_accounts(self):
        self.app.record_answer("owner")  # must not raise


if __name__ == "__main__":
    unittest.main()
