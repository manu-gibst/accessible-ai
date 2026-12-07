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
