from io import BytesIO
from pathlib import Path
import unittest
from zipfile import ZipFile

from scripts.package_skill import ZIP_PATH, build_zip


class SkillPackageTests(unittest.TestCase):
    def test_committed_zip_matches_the_skill_folder(self):
        self.assertEqual(Path(ZIP_PATH).read_bytes(), build_zip(),
                         "Run python scripts/package_skill.py and commit the zip.")

    def test_installed_package_includes_the_download(self):
        import tomllib
        project = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertIn("web/downloads/*", project["tool"]["setuptools"]["package-data"]["accessible_ai"])

    def test_zip_installs_as_a_skill_folder(self):
        names = ZipFile(BytesIO(build_zip())).namelist()
        self.assertEqual(sorted(names), ["_build-knowledge-pack/SKILL.md",
                                         "_build-knowledge-pack/pack-format.md"])
