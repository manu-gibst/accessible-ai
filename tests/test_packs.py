# tests/test_packs.py
import hashlib
from io import BytesIO
import json
from pathlib import Path
import unittest
from unittest import mock

from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import NameObject, NumberObject

from accessible_ai import packs
from accessible_ai.packs import PackError, is_landscape, pack_root, read_pack


def image_pdf(count=2, size=(1600, 900)):
    pages = [Image.new("RGB", size, (255, 255, 255 - 40 * n)) for n in range(count)]
    out = BytesIO()
    pages[0].save(out, format="PDF", save_all=True, append_images=pages[1:])
    return out.getvalue()


def text_pdf():
    """A portrait PDF with one text page and one blank (scan-like) page."""
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    writer.add_blank_page(width=595, height=842)
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def slide(n, **extra):
    return {"slide": n, "title": f"Slide {n}", "text": "Update rule", "visual": "",
            "equations": [r"\eta"], "concepts": ["gradient descent"], "synonyms": ["GD"],
            "questions": [], **extra}


class PackRootTests(unittest.TestCase):
    def test_root_is_the_top_folder_or_nothing(self):
        self.assertEqual(pack_root(["Uni/knowledge-pack.json", "Uni/a/l1.pdf"]), "Uni/")
        self.assertEqual(pack_root(["knowledge-pack.json", "l1.pdf"]), "")
        self.assertIsNone(pack_root(["Uni/a/l1.pdf"]))

    def test_pack_below_the_top_is_refused(self):
        with self.assertRaisesRegex(PackError, "top of the folder"):
            pack_root(["Uni/COMP/knowledge-pack.json", "Uni/COMP/l1.pdf"])


class ReadPackTests(unittest.TestCase):
    def setUp(self):
        self.deck = image_pdf(3)
        self.pack = {"format": 1, "files": [{
            "path": "COMP/l4.pdf", "sha256": sha(self.deck), "kind": "slides",
            "title": "Lecture 4: Optimisation",
            "topics": [{"title": "Gradient descent", "first": 1, "last": 3, "summary": "GD."}],
            "slides": [slide(1), slide(3)],
        }]}

    def read(self, pack, pdfs):
        return read_pack(json.dumps(pack).encode(), pdfs, "Uni/")

    def test_slides_are_read_from_the_pack(self):
        decks, references, plain = self.read(self.pack, {"Uni/COMP/l4.pdf": self.deck})
        self.assertEqual((references, plain), ([], {}))
        self.assertEqual(decks[0].path, "Uni/COMP/l4.pdf")
        self.assertEqual([s["slide"] for s in decks[0].slides], [1, 3])
        self.assertEqual(decks[0].pdf, self.deck)

    def test_changed_pdf_is_refused_by_name(self):
        with self.assertRaisesRegex(PackError, "COMP/l4.pdf changed after the pack was built"):
            self.read(self.pack, {"Uni/COMP/l4.pdf": image_pdf(4)})

    def test_missing_pdf_and_bad_slide_numbers_are_refused(self):
        with self.assertRaisesRegex(PackError, "was not uploaded"):
            self.read(self.pack, {})
        self.pack["files"][0]["slides"] = [slide(9)]
        with self.assertRaisesRegex(PackError, "slide 9"):
            self.read(self.pack, {"Uni/COMP/l4.pdf": self.deck})

    def test_unknown_format_is_refused(self):
        self.pack["format"] = 2
        with self.assertRaisesRegex(PackError, "different version of the skill"):
            self.read(self.pack, {"Uni/COMP/l4.pdf": self.deck})

    def test_landscape_pdf_without_records_is_refused_and_portrait_is_plain(self):
        with self.assertRaisesRegex(PackError, "looks like lecture slides but has no records"):
            read_pack(None, {"Uni/l9.pdf": image_pdf(1)}, "Uni/")
        portrait = image_pdf(1, size=(900, 1270))
        self.assertEqual(read_pack(None, {"Uni/scan.pdf": portrait}, "Uni/")[2], {"Uni/scan.pdf": portrait})

    def test_sections_use_transcription_for_pages_without_text(self):
        document = text_pdf()
        pack = {"format": 1, "files": [{
            "path": "fire.pdf", "sha256": sha(document), "kind": "document",
            "title": "Fire Safety Policy", "summary": "What to do in a fire.",
            "sections": [{"title": "Evacuation", "first_page": 1, "last_page": 2, "summary": "",
                          "keywords": ["evacuation"], "synonyms": [], "questions": [],
                          "transcription": {"1": "Leave by the nearest exit.", "2": "Meet at car park B."}}],
        }]}
        _, references, _ = read_pack(json.dumps(pack).encode(), {"fire.pdf": document}, "")
        section = references[0].sections[0]
        self.assertEqual(section["text"], "Leave by the nearest exit.\n\nMeet at car park B.")
        self.assertTrue(section["transcribed"])
        del pack["files"][0]["sections"][0]["transcription"]["2"]
        with self.assertRaisesRegex(PackError, "fire.pdf page 2 has no text layer and no transcription"):
            read_pack(json.dumps(pack).encode(), {"fire.pdf": document}, "")

    def test_unexpected_errors_name_the_file_and_hide_their_text(self):
        document = text_pdf()
        pack = {"format": 1, "files": [{
            "path": "fire.pdf", "sha256": sha(document), "kind": "document", "title": "Fire",
            "sections": [{"title": "Evacuation", "first_page": 1, "last_page": 1}]}]}
        with mock.patch.object(packs, "page_texts", side_effect=OSError(r"C:\srv\secret\fire.pdf")):
            with self.assertRaises(PackError) as caught:
                read_pack(json.dumps(pack).encode(), {"fire.pdf": document}, "")
        self.assertEqual(str(caught.exception), "fire.pdf could not be read as a PDF.")
        with self.assertRaises(PackError) as caught:  # a spooled file that cannot be read
            read_pack(None, {"Uni/l9.pdf": Path("missing-spool-file.part")}, "Uni/")
        self.assertEqual(str(caught.exception), "l9.pdf could not be read as a PDF.")
        with mock.patch.object(packs, "_deck", side_effect=TypeError("lazy pypdf error")):
            with self.assertRaises(PackError) as caught:
                self.read(self.pack, {"Uni/COMP/l4.pdf": self.deck})
        self.assertEqual(str(caught.exception), "COMP/l4.pdf could not be read as a PDF.")

    def test_landscape_check_reads_an_indirect_rotate(self):
        writer = PdfWriter()
        page = writer.add_blank_page(width=900, height=1600)  # portrait, shown turned a quarter
        page[NameObject("/Rotate")] = writer._add_object(NumberObject(90))
        out = BytesIO()
        writer.write(out)
        self.assertTrue(is_landscape(out.getvalue()))


if __name__ == "__main__":
    unittest.main()
