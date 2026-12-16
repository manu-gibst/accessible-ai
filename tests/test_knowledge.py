import base64
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from pypdf import PdfWriter

from accessible_ai.knowledge import KnowledgeBase


def upload(name, text):
    return {"name": name, "data": base64.b64encode(text.encode()).decode()}


class KnowledgeTests(unittest.TestCase):
    def test_replaces_persists_and_clears_selected_documents(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "knowledge.json"
            base = KnowledgeBase(path)
            status = base.replace([upload("course/notes.md", "The answer is 42.")])
            self.assertEqual(status["documents"], ["course/notes.md"])
            self.assertIn("The answer is 42", KnowledgeBase(path).snapshot.relevant_context("answer"))
            base.clear()
            self.assertFalse(path.exists())
            self.assertEqual(base.status()["documents"], [])

    def test_large_knowledge_base_selects_relevant_excerpts(self):
        base = KnowledgeBase()
        base.replace([
            upload("biology.md", "Photosynthesis turns light into chemical energy. " * 155),
            upload("history.md", "The treaty was signed after the war. " * 155),
        ])
        context = base.snapshot.relevant_context("photosynthesis light chemical energy", limit=2)
        self.assertIn("biology.md", context)
        self.assertNotIn("history.md", context)

    def test_more_than_twenty_documents_and_eight_megabytes_of_upload(self):
        base = KnowledgeBase()
        files = [upload(f"note-{index}.txt", f"Document {index}")
                 for index in range(21)]
        files.append({
            "name": "large.txt",
            "data": base64.b64encode(b" " * (8 * 1024 * 1024 + 1) + b"Useful note").decode(),
        })
        status = base.replace(files)
        self.assertEqual(len(status["documents"]), 22)
        self.assertIn("large.txt", status["documents"])

    def test_rejects_unreadable_and_unsafe_documents(self):
        base = KnowledgeBase()
        with self.assertRaisesRegex(ValueError, "relative"):
            base.replace([upload("../secret.txt", "data")])
        with self.assertRaisesRegex(ValueError, "Supported"):
            base.replace([upload("script.exe", "data")])
        self.assertEqual(base.status()["documents"], [])

    def test_extracts_docx_text(self):
        output = BytesIO()
        with ZipFile(output, "w") as archive:
            archive.writestr("word/document.xml", """
                <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
                  <w:body><w:p><w:r><w:t>Photosynthesis notes</w:t></w:r></w:p></w:body>
                </w:document>
            """)
        base = KnowledgeBase()
        base.replace([{"name": "notes.docx", "data": base64.b64encode(output.getvalue()).decode()}])
        self.assertIn("Photosynthesis notes", base.snapshot.relevant_context("photosynthesis"))

    def test_pdf_without_selectable_text_is_rejected(self):
        output = BytesIO()
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        writer.write(output)
        base = KnowledgeBase()
        with self.assertRaisesRegex(ValueError, "no selectable text"):
            base.replace([{"name": "scan.pdf", "data": base64.b64encode(output.getvalue()).decode()}])


import hashlib
import json as json_module
from PIL import Image
from unittest.mock import AsyncMock

from accessible_ai.knowledge import KnowledgeUpload, knowledge_bytes
from accessible_ai.packs import PackError


def slide_pdf(count=2):
    pages = [Image.new("RGB", (1600, 900), (255, 255, 255 - 50 * n)) for n in range(count)]
    out = BytesIO()
    pages[0].save(out, format="PDF", save_all=True, append_images=pages[1:])
    return out.getvalue()


def pack_for(raw, path="COMP/l4.pdf"):
    return json_module.dumps({"format": 1, "files": [{
        "path": path, "sha256": hashlib.sha256(raw).hexdigest(), "kind": "slides",
        "title": "Lecture 4", "slides": [{"slide": 1, "title": "Gradient descent"},
                                         {"slide": 2, "title": "Momentum"}]}]}).encode()


def collect(files):
    upload = KnowledgeUpload()
    for name, raw in files.items():
        upload.begin_file(name)
        upload.append(base64.b64encode(raw).decode())
        upload.finish_file()
    return upload


class PackUploadTests(unittest.IsolatedAsyncioTestCase):
    async def test_pack_upload_stores_records_and_pictures_and_replaces_the_old_ones(self):
        raw = slide_pdf()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "knowledge.json"
            base = KnowledgeBase(path)
            progress = AsyncMock()
            status = await collect({"Uni/knowledge-pack.json": pack_for(raw), "Uni/COMP/l4.pdf": raw,
                                    "Uni/notes.md": b"Momentum keeps a velocity."}).commit(base, progress)
            self.assertEqual(status["documents"], ["Uni/notes.md", "Uni/COMP/l4.pdf"])
            self.assertEqual((status["slides"], status["sections"]), (2, 0))
            self.assertEqual(progress.await_args.args[0], {"type": "knowledge_progress", "done": 2, "total": 2})
            reloaded = KnowledgeBase(path).snapshot
            deck = reloaded.decks[0]
            self.assertTrue(reloaded.slide_image(deck, deck["slides"][0]).startswith(b"\xff\xd8"))
            self.assertGreater(knowledge_bytes(Path(directory)), 0)
            old_folder = Path(directory) / "knowledge-slides" / deck["folder"]
            await collect({"notes.md": b"Only notes now."}).commit(base)
            self.assertFalse(old_folder.exists())
            self.assertEqual(base.status()["slides"], 0)

    async def test_refused_upload_keeps_the_old_knowledge_base(self):
        base = KnowledgeBase()
        base.replace([upload("keep.md", "Keep me.")])
        with self.assertRaisesRegex(PackError, "no records"):
            await collect({"l9.pdf": slide_pdf()}).commit(base)
        self.assertEqual(base.status()["documents"], ["keep.md"])

    def test_only_the_pack_file_may_be_json(self):
        upload_ = KnowledgeUpload()
        upload_.begin_file("Uni/knowledge-pack.json")
        with self.assertRaisesRegex(ValueError, "Supported"):
            KnowledgeUpload().begin_file("Uni/other.json")


class GenerationTests(unittest.TestCase):
    def test_every_change_writes_a_fresh_generation_and_reload_keeps_it(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "knowledge.json"
            base = KnowledgeBase(path)
            base.replace([upload("a.md", "First.")])
            first = base.snapshot.generation
            self.assertRegex(first, r"^[0-9a-f]{32}$")
            self.assertEqual(json_module.loads(path.read_text(encoding="utf-8"))["generation"], first)
            self.assertEqual(KnowledgeBase(path).snapshot.generation, first)
            base.replace([upload("a.md", "First.")])
            second = base.snapshot.generation
            self.assertNotEqual(second, first)
            base.clear()
            self.assertNotIn(base.snapshot.generation, {first, second})

    def test_a_version_1_file_still_loads(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "knowledge.json"
            path.write_text(json_module.dumps({"version": 1, "documents": [["notes.md", "Old fact."]]}),
                            encoding="utf-8")
            base = KnowledgeBase(path)
            self.assertEqual(base.status()["documents"], ["notes.md"])
            self.assertIn("Old fact.", base.snapshot.relevant_context("fact"))
            self.assertEqual(base.snapshot.generation, "")
