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
