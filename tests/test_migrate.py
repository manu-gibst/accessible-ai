import tempfile
import unittest
from pathlib import Path

from accessible_ai.migrate import migrate_owner_data


class MigrateOwnerDataTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.data = Path(self.folder.name)

    def tearDown(self):
        self.folder.cleanup()

    def legacy(self):
        (self.data / "photos").mkdir()
        (self.data / "photos" / "a.jpg").write_bytes(b"jpg")
        (self.data / "knowledge.json").write_text("{}", encoding="utf-8")
        (self.data / "whatsapp-auth").mkdir()
        (self.data / "whatsapp-auth" / "s").write_text("x", encoding="utf-8")
        (self.data / "whatsapp-recipients.json").write_text("[]", encoding="utf-8")

    def test_moves_photos_and_knowledge_only(self):
        self.legacy()
        self.assertTrue(migrate_owner_data(self.data))
        owner = self.data / "users" / "owner"
        self.assertEqual((owner / "photos" / "a.jpg").read_bytes(), b"jpg")
        self.assertTrue((owner / "knowledge.json").exists())
        self.assertFalse((self.data / "photos").exists())
        self.assertFalse((self.data / "knowledge.json").exists())
        self.assertTrue((self.data / "whatsapp-auth" / "s").exists())
        self.assertTrue((self.data / "whatsapp-recipients.json").exists())

    def test_second_call_changes_nothing(self):
        self.legacy()
        migrate_owner_data(self.data)
        self.assertFalse(migrate_owner_data(self.data))
        self.assertTrue((self.data / "users" / "owner" / "photos" / "a.jpg").exists())

    def test_never_merges_into_an_existing_owner_folder(self):
        (self.data / "users" / "owner").mkdir(parents=True)
        self.legacy()
        self.assertFalse(migrate_owner_data(self.data))
        self.assertTrue((self.data / "photos" / "a.jpg").exists())
        self.assertFalse((self.data / "users" / "owner" / "photos").exists())

    def test_empty_data_dir_creates_nothing(self):
        self.assertFalse(migrate_owner_data(self.data))
        self.assertFalse((self.data / "users").exists())


if __name__ == "__main__":
    unittest.main()
