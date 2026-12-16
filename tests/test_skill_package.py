from io import BytesIO
from pathlib import Path
import unittest
from zipfile import ZipFile

from scripts.package_skill import ZIP_PATH, build_zip


class SkillPackageTests(unittest.TestCase):
    def test_committed_zip_matches_the_skill_folder(self):
        self.assertEqual(Path(ZIP_PATH).read_bytes(), build_zip(),
                         "Run python scripts/package_skill.py and commit the zip.")

    def test_zip_installs_as_a_skill_folder(self):
        names = ZipFile(BytesIO(build_zip())).namelist()
        self.assertEqual(sorted(names), ["_build-knowledge-pack/SKILL.md",
                                         "_build-knowledge-pack/pack-format.md"])
