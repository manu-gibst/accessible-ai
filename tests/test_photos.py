from io import BytesIO
from pathlib import Path
import tempfile
import unittest

from PIL import Image

from accessible_ai.photos import PhotoStore


def image_bytes():
    output = BytesIO()
    Image.new("RGB", (160, 120), "blue").save(output, "PNG")
    return output.getvalue()


class PhotoStoreTests(unittest.TestCase):
    def test_restart_removes_legacy_codex_transcript_from_photo_error(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PhotoStore(directory)
            photo = store.add(image_bytes())
            store.processing(photo["id"])
            store.fail(photo["id"], "Codex failed: user Private question\\nERROR: model_not_found")
            restarted = PhotoStore(directory)
            self.assertNotIn("Private question", restarted.get(photo["id"])["error"])
            self.assertIn("Try", restarted.get(photo["id"])["error"])

    def test_photos_survive_restart_and_removal_deletes_files(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PhotoStore(directory)
            photo = store.add(image_bytes())
            self.assertEqual(photo["state"], "Pending")
            store.processing(photo["id"])
            store.complete_ai(photo["id"], "Answer")
            self.assertEqual(store.get(photo["id"])["state"], "Processing")
            store.mark_finished(photo["id"])
            restarted = PhotoStore(directory)
            self.assertEqual(restarted.get(photo["id"])["answer"], "Answer")
            self.assertEqual(len(restarted.list()), 1)
            restarted.remove(photo["id"])
            self.assertEqual(restarted.list(), [])
            self.assertFalse((Path(directory) / f"{photo['id']}.jpg").exists())

    def test_interrupted_processing_returns_to_pending_on_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PhotoStore(directory)
            photo = store.add(image_bytes())
            store.processing(photo["id"])
            restarted = PhotoStore(directory)
            self.assertEqual(restarted.get(photo["id"])["state"], "Pending")

    def test_completed_answer_waits_for_review_across_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PhotoStore(directory)
            photo = store.add(image_bytes())
            store.processing(photo["id"])
            store.complete_ai(photo["id"], "Answer")
            restarted = PhotoStore(directory)
            self.assertEqual(restarted.get(photo["id"])["state"], "Processing")
            self.assertEqual(restarted.get(photo["id"])["ai_status"], "done")

    def test_completed_photo_has_private_stable_share_token_revoked_on_removal(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PhotoStore(directory)
            photo = store.add(image_bytes())
            store.processing(photo["id"])
            store.complete_ai(photo["id"], "Answer")
            token = store.get(photo["id"])["share_token"]
            self.assertEqual(len(token), 43)
            self.assertNotIn("share_token", store.list()[0])
            restarted = PhotoStore(directory)
            self.assertEqual(restarted.shared(token)["answer"], "Answer")
            self.assertTrue(restarted.shared_image(token).startswith(b"\xff\xd8\xff"))
            restarted.remove(photo["id"])
            with self.assertRaisesRegex(ValueError, "not found"):
                restarted.shared(token)

    def test_existing_completed_photo_receives_stable_private_link_on_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PhotoStore(directory)
            photo = store.add(image_bytes())
            store.processing(photo["id"])
            store.complete_ai(photo["id"], "Answer")
            store.get(photo["id"]).pop("share_token")
            store._save()
            restarted = PhotoStore(directory)
            token = restarted.get(photo["id"])["share_token"]
            self.assertEqual(len(token), 43)
            self.assertEqual(PhotoStore(directory).get(photo["id"])["share_token"], token)
            self.assertNotIn("share_token", restarted.list()[0])


class PhotoGroupTests(unittest.TestCase):
    def three(self, directory):
        store = PhotoStore(directory)
        return store, [store.add(image_bytes())["id"] for _ in range(3)]

    def test_group_completes_together_and_removes_together(self):
        with tempfile.TemporaryDirectory() as directory:
            store, ids = self.three(directory)
            store.processing_group(ids[:2], "11111111-1111-4111-8111-111111111111")
            store.complete_ai(ids[0], "Both")
            self.assertEqual(store.get(ids[0])["photo_ids"], ids[:2])
            self.assertEqual(store.get(ids[1])["merged_into"], ids[0])
            self.assertEqual(store.get(ids[1])["state"], "Finished")
            with self.assertRaises(ValueError):
                store.remove(ids[1])
            store.remove(ids[0])
            self.assertEqual([item["id"] for item in store.items], [ids[2]])
            self.assertFalse((Path(directory) / f"{ids[1]}.jpg").exists())

    def test_failure_returns_every_photo_to_pending_and_ungroups(self):
        with tempfile.TemporaryDirectory() as directory:
            store, ids = self.three(directory)
            store.processing_group(ids, "11111111-1111-4111-8111-111111111111")
            store.fail(ids[0], "Claude broke")
            for photo_id in ids:
                item = store.get(photo_id)
                self.assertEqual(item["state"], "Pending")
                self.assertNotIn("merged_into", item)
                self.assertNotIn("photo_ids", item)

    def test_restart_mid_answer_ungroups(self):
        with tempfile.TemporaryDirectory() as directory:
            store, ids = self.three(directory)
            store.processing_group(ids[:2], "11111111-1111-4111-8111-111111111111")
            restarted = PhotoStore(directory)
            self.assertTrue(all(restarted.get(i)["state"] == "Pending" for i in ids))
            self.assertNotIn("merged_into", restarted.get(ids[1]))

    def test_group_needs_two_to_eight_distinct_pending_photos(self):
        with tempfile.TemporaryDirectory() as directory:
            store, ids = self.three(directory)
            for bad in ([ids[0]], [ids[0], ids[0]], ids * 3):
                with self.assertRaises(ValueError):
                    store.processing_group(bad, "x")
            store.processing(ids[1])
            with self.assertRaises(ValueError):
                store.processing_group(ids[:2], "x")
