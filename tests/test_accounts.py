import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from accessible_ai.accounts import (
    ADMIN_SESSION_TTL, OWNER_ID, PAIRING_TTL, AccountError, AccountStore,
)


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


class AccountStoreTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.clock = Clock()
        self.path = Path(self.folder.name) / "accounts.db"
        self.store = AccountStore(self.path, clock=self.clock)

    def tearDown(self):
        self.store.close()
        self.folder.cleanup()

    def test_owner_exists_and_cannot_be_revoked_or_deleted(self):
        self.assertIn(OWNER_ID, self.store.user_ids())
        with self.assertRaises(AccountError):
            self.store.revoke_user(OWNER_ID)
        with self.assertRaises(AccountError):
            self.store.delete_user(OWNER_ID)

    def test_create_user_validates_the_name(self):
        for bad in ("", "   ", "x" * 41, "a\nb"):
            with self.assertRaises(AccountError, msg=repr(bad)):
                self.store.create_user(bad)
        user = self.store.create_user("  Amina  ")
        self.assertEqual(user["name"], "Amina")
        self.assertEqual(len(user["id"]), 12)

    def test_invite_is_reusable_and_makes_a_viewer_device_each_time(self):
        user = self.store.create_user("Amina")
        invite = self.store.new_invite(user["id"])
        secret, device = self.store.redeem(invite)
        self.assertEqual((device.user_id, device.role), (user["id"], "viewer"))
        self.assertEqual(self.store.authenticate(secret), device)
        again, other = self.store.redeem(invite)
        self.assertEqual((other.user_id, other.role), (user["id"], "viewer"))
        self.assertNotEqual(other.id, device.id)
        self.assertEqual(self.store.authenticate(secret), device)

    def test_personal_link_signs_in_as_the_person_without_making_a_device(self):
        user = self.store.create_user("Amina")
        link = self.store.new_invite(user["id"])
        self.assertEqual(self.store.link_user(link), user["id"])
        self.clock.now += 400 * 24 * 3600  # never expires
        self.assertEqual(self.store.link_user(link), user["id"])
        self.assertEqual(self.store.device_ids(user["id"]), [])

    def test_personal_link_stops_when_replaced_revoked_or_unknown(self):
        user = self.store.create_user("Amina")
        old = self.store.new_invite(user["id"])
        new = self.store.new_invite(user["id"])
        self.assertIsNone(self.store.link_user(old))
        self.assertEqual(self.store.link_user(new), user["id"])
        self.assertIsNone(self.store.link_user(self.store.new_pairing(user["id"])))
        for bad in ("", None, 5, "nope"):
            self.assertIsNone(self.store.link_user(bad))
        self.store.revoke_user(user["id"])
        self.assertIsNone(self.store.link_user(new))

    def test_personal_link_can_be_shown_again_and_follows_a_new_link(self):
        user = self.store.create_user("Amina")
        first = self.store.personal_link(user["id"])
        self.assertEqual(self.store.personal_link(user["id"]), first)  # same link every time
        self.assertEqual(self.store.link_user(first), user["id"])
        newer = self.store.new_invite(user["id"])
        self.assertEqual(self.store.personal_link(user["id"]), newer)
        self.assertIsNone(self.store.link_user(first))

    def test_personal_link_for_an_old_person_keeps_their_earlier_link_working(self):
        user = self.store.create_user("Amina")
        earlier = self.store.new_invite(user["id"])
        self.store.db.execute("DELETE FROM links")  # as stored before links were kept
        shown = self.store.personal_link(user["id"])
        self.assertNotEqual(shown, earlier)
        self.assertEqual(self.store.link_user(earlier), user["id"])
        self.assertEqual(self.store.link_user(shown), user["id"])

    def test_personal_link_is_gone_after_revoke(self):
        user = self.store.create_user("Amina")
        link = self.store.personal_link(user["id"])
        self.store.revoke_user(user["id"])
        self.assertIsNone(self.store.link_user(link))
        with self.assertRaises(AccountError):
            self.store.personal_link(user["id"])

    def test_admin_sessions_expire_and_end(self):
        secret = self.store.new_admin_session("owner@example.com")
        self.assertEqual(self.store.admin_session(secret), "owner@example.com")
        for bad in ("", None, "nope"):
            self.assertIsNone(self.store.admin_session(bad))
        self.store.end_admin_session(secret)
        self.assertIsNone(self.store.admin_session(secret))
        old = self.store.new_admin_session("owner@example.com")
        self.clock.now += ADMIN_SESSION_TTL + 1
        self.assertIsNone(self.store.admin_session(old))
        stored = [row[0] for row in self.store.db.execute("SELECT hash FROM admin_sessions")]
        self.assertNotIn(old, stored)  # only a hash is stored

    def test_pairing_redeems_once(self):
        user = self.store.create_user("Amina")
        pairing = self.store.new_pairing(user["id"])
        self.store.redeem(pairing)
        with self.assertRaises(AccountError):
            self.store.redeem(pairing)

    def test_a_new_invite_replaces_the_old_one(self):
        user = self.store.create_user("Amina")
        old = self.store.new_invite(user["id"])
        secret, _ = self.store.redeem(old)
        pairing = self.store.new_pairing(user["id"])
        new = self.store.new_invite(user["id"])
        with self.assertRaises(AccountError):
            self.store.redeem(old)
        self.assertIsNotNone(self.store.authenticate(secret))  # signed-in phones stay signed in
        self.store.redeem(new)
        self.store.redeem(pairing)  # pairing codes are not touched

    def test_pairing_makes_a_camera_device_for_the_same_user(self):
        user = self.store.create_user("Amina")
        secret, device = self.store.redeem(self.store.new_pairing(user["id"]))
        self.assertEqual((device.user_id, device.role), (user["id"], "camera"))

    def test_codes_expire(self):
        user = self.store.create_user("Amina")
        invite = self.store.new_invite(user["id"])
        pairing = self.store.new_pairing(user["id"])
        self.clock.now += PAIRING_TTL + 1
        with self.assertRaises(AccountError):
            self.store.redeem(pairing)
        self.clock.now += 10 * 365 * 24 * 3600
        self.store.redeem(invite)  # an invite never expires
        self.store.redeem(invite)

    def test_device_and_pairing_secrets_are_stored_only_as_hashes(self):
        # The personal link is kept readable on purpose (the owner copies it from /admin).
        user = self.store.create_user("Amina")
        pairing = self.store.new_pairing(user["id"])
        secret, _ = self.store.redeem(self.store.new_pairing(user["id"]))
        session = self.store.new_admin_session("owner@example.com")
        self.store.close()
        raw = self.path.read_bytes()
        for plain in (pairing, secret, session):
            self.assertNotIn(plain.encode(), raw)
        wal = Path(str(self.path) + "-wal")
        if wal.exists():
            for plain in (pairing, secret, session):
                self.assertNotIn(plain.encode(), wal.read_bytes())
        self.store = AccountStore(self.path, clock=self.clock)

    def test_unknown_or_empty_secrets_do_not_authenticate(self):
        self.assertIsNone(self.store.authenticate(""))
        self.assertIsNone(self.store.authenticate("nope"))

    def test_revoking_a_device_stops_it_only(self):
        user = self.store.create_user("Amina")
        first, a = self.store.redeem(self.store.new_invite(user["id"]))
        second, b = self.store.redeem(self.store.new_invite(user["id"]))
        self.assertTrue(self.store.revoke_device(a.id))
        self.assertIsNone(self.store.authenticate(first))
        self.assertEqual(self.store.authenticate(second), b)

    def test_revoking_a_user_stops_all_devices_and_codes(self):
        user = self.store.create_user("Amina")
        secret, _ = self.store.redeem(self.store.new_invite(user["id"]))
        spare = self.store.new_invite(user["id"])
        self.store.revoke_user(user["id"])
        self.assertIsNone(self.store.authenticate(secret))
        with self.assertRaises(AccountError):
            self.store.redeem(spare)

    def test_delete_user_removes_everything(self):
        user = self.store.create_user("Amina")
        secret, device = self.store.redeem(self.store.new_invite(user["id"]))
        self.store.delete_user(user["id"])
        self.assertIsNone(self.store.authenticate(secret))
        self.assertNotIn(user["id"], self.store.user_ids())
        self.assertEqual(self.store.device_ids(user["id"]), [])

    def test_idle_devices_stop_working_after_180_days(self):
        user = self.store.create_user("Amina")
        secret, _ = self.store.redeem(self.store.new_invite(user["id"]))
        self.clock.now += 180 * 86400 + 1
        self.assertIsNone(self.store.authenticate(secret))

    def test_authenticate_keeps_a_device_alive(self):
        user = self.store.create_user("Amina")
        secret, device = self.store.redeem(self.store.new_invite(user["id"]))
        for _ in range(4):
            self.clock.now += 100 * 86400
            self.assertEqual(self.store.authenticate(secret), device)

    def test_usage_counts_today_and_total(self):
        user = self.store.create_user("Amina")
        self.store.record_answer(user["id"])
        self.store.record_answer(user["id"])
        self.clock.now += 86400
        self.store.record_answer(user["id"])
        self.assertEqual(self.store.usage(user["id"]), (1, 3))

    def test_list_users_shows_devices_and_usage(self):
        user = self.store.create_user("Amina")
        _, device = self.store.redeem(self.store.new_invite(user["id"]))
        self.store.record_answer(user["id"])
        listed = {item["id"]: item for item in self.store.list_users()}
        entry = listed[user["id"]]
        self.assertEqual(entry["name"], "Amina")
        self.assertEqual([d["id"] for d in entry["devices"]], [device.id])
        self.assertEqual((entry["answers_today"], entry["answers_total"]), (1, 1))
        self.assertTrue(listed[OWNER_ID]["is_owner"])

    def test_a_corrupt_database_refuses_to_open(self):
        self.store.close()
        self.path.write_bytes(b"this is not a database" * 100)
        with self.assertRaises(sqlite3.DatabaseError):
            AccountStore(self.path)
        self.store = AccountStore(Path(self.folder.name) / "other.db")


if __name__ == "__main__":
    unittest.main()
