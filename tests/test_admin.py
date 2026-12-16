import asyncio
import json
import unittest

from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from accessible_ai.images import normalize_image
from accessible_ai.server import folder_stats

from multiuser_helpers import HostedCase, MASTER, image_bytes, next_message


def keys_in(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from keys_in(item)
    elif isinstance(value, list):
        for item in value:
            yield from keys_in(item)


class AdminTests(HostedCase):
    async def admin(self):
        return await self.stack.enter_async_context(connect(f"{self.base}?admin=1&token={MASTER}"))

    async def ask(self, admin, kind, expect="admin_users", **fields):
        await admin.send(json.dumps({"type": kind, **fields}))
        return await next_message(admin, expect)

    def person(self, users, user_id):
        return next(user for user in users["users"] if user["id"] == user_id)

    async def test_admin_needs_the_master_token(self):
        for headers in (self.headers(self.secret_a), self.headers(self.cam_a)):
            with self.assertRaises(InvalidStatus) as caught:
                async with connect(f"{self.base}?admin=1", additional_headers=headers):
                    pass
            self.assertIn(caught.exception.response.status_code, {401, 403})
        with self.assertRaises(InvalidStatus) as caught:
            async with connect(f"{self.base}?admin=1&token=wrong"):
                pass
        self.assertEqual(caught.exception.response.status_code, 401)
        with self.assertRaises(InvalidStatus):
            async with connect(f"{self.base}?admin=1"):
                pass

    async def test_a_person_cannot_send_admin_messages_on_a_normal_socket(self):
        viewer = await self.viewer(self.secret_a)
        await viewer.send(json.dumps({"type": "admin_list"}))
        self.assertEqual((await next_message(viewer, "error"))["type"], "error")

    async def test_create_user_returns_an_invite_that_redeems(self):
        admin = await self.admin()
        await admin.send(json.dumps({"type": "admin_create_user", "name": "Chidi"}))
        invite = await next_message(admin, "admin_invite")
        users = await next_message(admin, "admin_users")
        self.assertEqual(invite["name"], "Chidi")
        self.assertNotIn("expires_in", invite)  # invites do not expire
        self.assertTrue(invite["path"].startswith("/join/"))
        self.assertIn(invite["user_id"], [user["id"] for user in users["users"]])
        secret, device = self.accounts.redeem(invite["path"].removeprefix("/join/"))
        self.assertEqual((device.user_id, device.role), (invite["user_id"], "viewer"))

    async def test_bad_names_and_unknown_messages_are_errors(self):
        admin = await self.admin()
        for message in ({"type": "admin_create_user", "name": ""},
                        {"type": "admin_create_user", "name": 5},
                        {"type": "admin_new_invite", "user_id": "nobody"},
                        {"type": "admin_new_invite"},
                        {"type": "admin_revoke_device", "device_id": "nope"},
                        {"type": "admin_revoke_user", "user_id": "nope"},
                        {"type": "admin_delete_user", "user_id": "nope"},
                        {"type": "admin_nothing"}):
            await admin.send(json.dumps(message))
            self.assertEqual((await next_message(admin, "error"))["type"], "error")

    async def test_new_invite_for_an_existing_person(self):
        admin = await self.admin()
        await admin.send(json.dumps({"type": "admin_new_invite", "user_id": self.a["id"]}))
        invite = await next_message(admin, "admin_invite")
        self.assertEqual((invite["user_id"], invite["name"]), (self.a["id"], "Amina"))
        self.assertEqual(self.accounts.redeem(invite["path"].removeprefix("/join/"))[1].user_id,
                         self.a["id"])

    async def test_admin_list_shape_and_usage_counts(self):
        self.accounts.record_answer(self.a["id"])
        self.accounts.record_answer(self.a["id"])
        self.workspace_a.photos.add(normalize_image(image_bytes()))
        admin = await self.admin()
        users = await self.ask(admin, "admin_list")
        a = self.person(users, self.a["id"])
        self.assertEqual(
            set(a), {"id", "name", "created_at", "revoked", "is_owner", "devices",
                     "answers_today", "answers_total", "photos", "bytes", "knowledge_bytes"})
        self.assertEqual((a["name"], a["answers_today"], a["answers_total"]), ("Amina", 2, 2))
        self.assertEqual(a["photos"], 1)
        self.assertGreater(a["bytes"], 0)
        self.assertEqual({d["role"] for d in a["devices"]}, {"viewer", "camera"})
        self.assertEqual(set(a["devices"][0]), {"id", "role", "created_at", "last_seen", "revoked"})
        b = self.person(users, self.b["id"])
        self.assertEqual((b["photos"], b["answers_total"]), (0, 0))
        self.assertTrue(self.person(users, "owner")["is_owner"])

    async def test_admin_list_shows_each_knowledge_base_size(self):
        folder = self.app.workspace_dir(self.a["id"])
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "knowledge.json").write_text("x" * 1234, encoding="utf-8")
        admin = await self.admin()
        users = await self.ask(admin, "admin_list")
        self.assertEqual(self.person(users, self.a["id"])["knowledge_bytes"], 1234)
        self.assertEqual(self.person(users, self.b["id"])["knowledge_bytes"], 0)

    async def test_admin_payloads_never_carry_photo_or_answer_content(self):
        photo = self.workspace_a.photos.add(normalize_image(image_bytes()))
        self.workspace_a.photos.complete_ai(photo["id"], "SECRET ANSWER TEXT")
        admin = await self.admin()
        users = await self.ask(admin, "admin_list")
        self.assertFalse({"answer", "data", "image", "thumbnail"} & set(keys_in(users)))
        self.assertNotIn("SECRET ANSWER TEXT", json.dumps(users))

    async def test_revoke_device_closes_its_socket_and_blocks_it(self):
        viewer = await self.viewer(self.secret_a)
        device = self.accounts.authenticate(self.secret_a)
        admin = await self.admin()
        users = await self.ask(admin, "admin_revoke_device", device_id=device.id)
        self.assertTrue(next(d for d in self.person(users, self.a["id"])["devices"]
                             if d["id"] == device.id)["revoked"])
        await asyncio.wait_for(viewer.wait_closed(), 3)
        self.assertEqual((viewer.close_code, viewer.close_reason), (1008, "Access was removed."))
        self.assertIsNone(self.accounts.authenticate(self.secret_a))

    async def test_revoke_user_closes_every_socket_and_blocks_sign_in(self):
        viewer = await self.viewer(self.secret_a)
        phone = await self.phone(self.cam_a)
        other = await self.viewer(self.secret_b)
        admin = await self.admin()
        users = await self.ask(admin, "admin_revoke_user", user_id=self.a["id"])
        self.assertTrue(self.person(users, self.a["id"])["revoked"])
        for socket in (viewer, phone):
            await asyncio.wait_for(socket.wait_closed(), 3)
            self.assertEqual((socket.close_code, socket.close_reason), (1008, "Access was removed."))
        self.assertIsNone(self.accounts.authenticate(self.secret_a))
        self.assertIsNone(self.accounts.authenticate(self.cam_a))
        self.assertIsNotNone(self.accounts.authenticate(self.secret_b))
        self.assertIsNone(other.close_code)

    async def test_delete_user_removes_the_folder_and_the_registry_entry(self):
        self.workspace_a.photos.add(normalize_image(image_bytes()))
        folder = self.root / "users" / self.a["id"]
        self.assertTrue(folder.is_dir())
        viewer = await self.viewer(self.secret_a)
        admin = await self.admin()
        users = await self.ask(admin, "admin_delete_user", user_id=self.a["id"])
        self.assertNotIn(self.a["id"], [user["id"] for user in users["users"]])
        self.assertFalse(folder.exists())
        self.assertNotIn(self.a["id"], self.app.workspaces)
        self.assertTrue((self.root / "users" / self.b["id"]).is_dir())
        await asyncio.wait_for(viewer.wait_closed(), 3)
        self.assertEqual(viewer.close_code, 1008)
        self.assertIsNone(self.accounts.authenticate(self.secret_a))

    async def test_the_owner_cannot_be_revoked_or_deleted(self):
        admin = await self.admin()
        for kind in ("admin_revoke_user", "admin_delete_user"):
            await admin.send(json.dumps({"type": kind, "user_id": "owner"}))
            self.assertEqual((await next_message(admin, "error"))["type"], "error")
        self.assertTrue((self.root / "users" / "owner").is_dir())
        self.assertIn("owner", self.app.workspaces)
        self.assertIn("owner", self.accounts.user_ids())

    async def test_delete_only_touches_a_well_formed_id_inside_users(self):
        outside = self.root / "keep"
        outside.mkdir()
        self.assertIsNone(self.app.workspace_dir("../keep"))
        self.assertIsNone(self.app.workspace_dir("owner"))
        self.assertEqual(self.app.workspace_dir(self.a["id"]), self.root / "users" / self.a["id"])
        self.assertTrue(outside.exists())

    def test_folder_stats_counts_photos_but_not_thumbnails(self):
        photos = self.workspace_a.photos
        photos.add(normalize_image(image_bytes()))
        photos.add(normalize_image(image_bytes()))
        count, size = folder_stats(self.root / "users" / self.a["id"])
        self.assertEqual(count, 2)
        self.assertGreater(size, 0)
        self.assertEqual(folder_stats(self.root / "missing"), (0, 0))


if __name__ == "__main__":
    unittest.main()
