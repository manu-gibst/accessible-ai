import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from page_synth import a4_quad, render_scene
from scripts import page_bench


class BenchTests(unittest.TestCase):
    def run_bench(self, folder, *extra):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = page_bench.main([str(folder), *extra])
        return status, output.getvalue()

    def make_folder(self, mislabel=False):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        (folder / "good").mkdir()
        (folder / "bad").mkdir()
        page = render_scene(a4_quad((0.5, 0.45)))
        nowhere = render_scene([(-5, -5), (-4, -5), (-4, -4), (-5, -4)], background="clutter")
        cv2.imwrite(str(folder / ("bad" if mislabel else "good") / "page.png"), page)
        cv2.imwrite(str(folder / "bad" / "nothing.png"), nowhere)
        return folder

    def test_no_readable_photos_exit_nonzero(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        (folder / "good").mkdir()
        (folder / "bad").mkdir()
        (folder / "good" / "broken.jpg").write_bytes(b"not an image")
        status, text = self.run_bench(folder)
        self.assertEqual(status, 1)
        self.assertIn("no readable photos", text)

    def test_matching_labels_exit_zero_and_report_the_confusion_matrix(self):
        status, text = self.run_bench(self.make_folder())
        self.assertEqual(status, 0)
        self.assertIn("2/2 verdicts match their labels", text)
        self.assertNotIn("MISMATCH", text)

    def test_mismatch_is_flagged_and_exit_nonzero(self):
        status, text = self.run_bench(self.make_folder(mislabel=True))
        self.assertEqual(status, 1)
        self.assertIn("MISMATCH", text)

    def test_overlay_images_are_written_on_request(self):
        folder = self.make_folder()
        self.run_bench(folder, "--overlay")
        self.assertTrue((folder / "overlay" / "good_page.jpg").exists())
        self.assertTrue((folder / "overlay" / "bad_nothing.jpg").exists())


if __name__ == "__main__":
    unittest.main()
