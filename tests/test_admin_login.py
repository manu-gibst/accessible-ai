import json
import unittest

from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from accessible_ai.google_auth import GoogleVerifier

from multiuser_helpers import HostedCase, MASTER, ORIGIN, cookie_secret, next_message
from test_google_auth import CLIENT, KEY, OWNER, google_token


class AdminGoogleLoginTests(HostedCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.app.google = GoogleVerifier(CLIENT, OWNER, signing_key=lambda token: KEY.public_key())

    async def status_of(self, url, headers=None):
        with self.assertRaises(InvalidStatus) as caught:
            async with connect(url, additional_headers=headers):
                pass
        return caught.exception.response.status_code

    async def sign_in(self):
        """A Google sign-in handshake; returns (admin socket, admin cookie secret)."""
        websocket = await self.stack.enter_async_context(connect(
            f"{self.base}?admin=1&google={google_token()}", additional_headers={"Origin": ORIGIN}))
        hello = await next_message(websocket, "admin_hello")
        self.assertEqual(hello["email"], OWNER)
        cookie = websocket.response.headers["Set-Cookie"]
        for part in ("__Host-aai-admin=", "HttpOnly", "Secure", "SameSite=Strict", "Path=/"):
            self.assertIn(part, cookie)
        return websocket, cookie_secret(cookie)

    async def test_config_tells_the_page_the_client_id_without_signing_in(self):
        async with connect(f"{self.base}?admin=1&config=1") as websocket:
            config = json.loads(await websocket.recv())
        self.assertEqual(config, {"type": "admin_config", "google_client_id": CLIENT})
        self.app.google = None
        async with connect(f"{self.base}?admin=1&config=1") as websocket:
            self.assertEqual(json.loads(await websocket.recv())["google_client_id"], "")

    async def test_owner_signs_in_with_google_and_the_cookie_lets_them_back_in(self):
        admin, session = await self.sign_in()
        await admin.send(json.dumps({"type": "admin_list"}))
        users = await next_message(admin, "admin_users")
        self.assertIn(self.a["id"], [u["id"] for u in users["users"]])
        headers = {"Cookie": f"__Host-aai-admin={session}", "Origin": ORIGIN}
        async with connect(f"{self.base}?admin=1", additional_headers=headers) as again:
            self.assertEqual((await next_message(again, "admin_hello"))["email"], OWNER)

    async def test_wrong_account_or_bad_token_or_origin_is_refused(self):
        other = google_token(email="someone@example.com")
        self.assertEqual(await self.status_of(f"{self.base}?admin=1&google={other}",
                                              {"Origin": ORIGIN}), 401)
        self.assertEqual(await self.status_of(f"{self.base}?admin=1&google=garbage",
                                              {"Origin": ORIGIN}), 401)
        good = google_token()
        self.assertEqual(await self.status_of(f"{self.base}?admin=1&google={good}"), 403)
        self.assertEqual(await self.status_of(f"{self.base}?admin=1&google={good}",
                                              {"Origin": "https://evil.example"}), 403)
        self.app.google = None
        self.assertEqual(await self.status_of(f"{self.base}?admin=1&google={good}",
                                              {"Origin": ORIGIN}), 404)

    async def test_admin_cookie_needs_origin_and_a_live_session(self):
        _, session = await self.sign_in()
        cookie = {"Cookie": f"__Host-aai-admin={session}"}
        self.assertEqual(await self.status_of(f"{self.base}?admin=1", cookie), 403)
        self.assertEqual(await self.status_of(
            f"{self.base}?admin=1", {"Cookie": "__Host-aai-admin=nope", "Origin": ORIGIN}), 401)
        # The admin cookie is not a person's cookie: it opens nothing but admin.
        self.assertEqual(await self.status_of(
            f"{self.base}?preview=1", {**cookie, "Origin": ORIGIN}), 401)

    async def test_sign_out_ends_the_session(self):
        admin, session = await self.sign_in()
        await admin.send(json.dumps({"type": "admin_sign_out"}))
        await admin.wait_closed()
        self.assertEqual(await self.status_of(
            f"{self.base}?admin=1", {"Cookie": f"__Host-aai-admin={session}", "Origin": ORIGIN}),
            401)

    async def test_master_token_still_opens_admin(self):
        async with connect(f"{self.base}?admin=1&token={MASTER}") as admin:
            self.assertIsNone((await next_message(admin, "admin_hello"))["email"])

    async def test_people_list_carries_each_persons_link_to_copy(self):
        admin, _ = await self.sign_in()
        await admin.send(json.dumps({"type": "admin_list"}))
        users = {u["id"]: u for u in (await next_message(admin, "admin_users"))["users"]}
        link = users[self.a["id"]]["link"]
        self.assertTrue(link.startswith("/?key="))
        self.assertEqual(self.accounts.link_user(link.removeprefix("/?key=")), self.a["id"])
        await admin.send(json.dumps({"type": "admin_list"}))
        again = {u["id"]: u for u in (await next_message(admin, "admin_users"))["users"]}
        self.assertEqual(again[self.a["id"]]["link"], link)  # the same link every time
        await admin.send(json.dumps({"type": "admin_revoke_user", "user_id": self.b["id"]}))
        after = {u["id"]: u for u in (await next_message(admin, "admin_users"))["users"]}
        self.assertIsNone(after[self.b["id"]]["link"])


if __name__ == "__main__":
    unittest.main()
