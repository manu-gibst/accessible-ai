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
from unittest import mock
from unittest.mock import AsyncMock

from accessible_ai import knowledge as knowledge_module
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


def collect(files, folder=None):
    upload = KnowledgeUpload(folder)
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

    async def pack_base(self, directory):
        """A path-backed Knowledge Base holding one uploaded pack; returns (base, old slide folder)."""
        raw = slide_pdf()
        base = KnowledgeBase(Path(directory) / "knowledge.json")
        await collect({"Uni/knowledge-pack.json": pack_for(raw), "Uni/COMP/l4.pdf": raw},
                      directory).commit(base)
        return base, base.snapshot.decks[0]["folder"]

    def assert_untouched(self, directory, base, old_folder):
        self.assertEqual(list(Path(directory).glob(".knowledge-upload-*")), [])
        self.assertEqual([child.name for child in (Path(directory) / "knowledge-slides").iterdir()],
                         [old_folder])
        self.assertEqual(KnowledgeBase(base.path).snapshot.decks[0]["folder"], old_folder)
        self.assertEqual(base.status()["slides"], 2)

    async def test_files_are_spooled_in_the_workspace_folder_and_removed_after_commit(self):
        raw = slide_pdf()
        with tempfile.TemporaryDirectory() as directory:
            base = KnowledgeBase(Path(directory) / "knowledge.json")
            upload_ = collect({"Uni/knowledge-pack.json": pack_for(raw), "Uni/COMP/l4.pdf": raw}, directory)
            spools = list(Path(directory).glob(".knowledge-upload-*"))
            self.assertEqual(len(spools), 1)
            self.assertIn(raw, [path.read_bytes() for path in spools[0].iterdir()])
            await upload_.commit(base)
            self.assertFalse(spools[0].exists())

    async def test_refused_upload_leaves_no_spool_and_no_new_slide_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            base, old_folder = await self.pack_base(directory)
            raw = slide_pdf(3)
            with self.assertRaisesRegex(PackError, "changed after the pack was built"):
                await collect({"Uni/knowledge-pack.json": pack_for(slide_pdf()), "Uni/COMP/l4.pdf": raw},
                              directory).commit(base)
            self.assert_untouched(directory, base, old_folder)

    async def test_failing_render_leaves_no_spool_and_no_new_slide_folder(self):
        def broken(raw, numbers):
            yield numbers[0], b"\xff\xd8first"
            raise RuntimeError(r"C:\server\path failed")

        with tempfile.TemporaryDirectory() as directory:
            base, old_folder = await self.pack_base(directory)
            raw = slide_pdf()
            with mock.patch.object(knowledge_module, "iter_slides", broken):
                with self.assertRaises(PackError) as caught:
                    await collect({"Uni/knowledge-pack.json": pack_for(raw), "Uni/COMP/l4.pdf": raw},
                                  directory).commit(base)
            self.assertEqual(str(caught.exception), "Uni/COMP/l4.pdf could not be read as a PDF.")
            self.assert_untouched(directory, base, old_folder)

    async def test_failing_swap_leaves_no_spool_and_no_new_slide_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            base, old_folder = await self.pack_base(directory)
            raw = slide_pdf()
            with mock.patch.object(knowledge_module.os, "replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    await collect({"Uni/knowledge-pack.json": pack_for(raw), "Uni/COMP/l4.pdf": raw},
                                  directory).commit(base)
            self.assert_untouched(directory, base, old_folder)

    async def test_closing_an_unfinished_upload_removes_its_spool(self):
        with tempfile.TemporaryDirectory() as directory:
            upload_ = collect({"Uni/COMP/l4.pdf": slide_pdf()}, directory)
            upload_.begin_file("Uni/notes.md")
            upload_.append(base64.b64encode(b"half").decode())
            upload_.close()
            self.assertEqual(list(Path(directory).glob(".knowledge-upload-*")), [])

    def test_only_the_pack_file_may_be_json(self):
        upload_ = KnowledgeUpload()
        upload_.begin_file("Uni/knowledge-pack.json")
        with self.assertRaisesRegex(ValueError, "Supported"):
            KnowledgeUpload().begin_file("Uni/other.json")


class ExtractionErrorTests(unittest.TestCase):
    def test_unexpected_pdf_errors_name_the_file(self):
        with mock.patch.object(knowledge_module, "PdfReader", side_effect=TypeError("lazy pypdf error")):
            with self.assertRaises(ValueError) as caught:
                knowledge_module.extract_text("Uni/notes.pdf", b"%PDF-1.4")
        self.assertEqual(str(caught.exception), "Uni/notes.pdf: could not extract text.")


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
