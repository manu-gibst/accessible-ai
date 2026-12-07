"""Small, local document index for image-grounded answers."""

import base64
import binascii
from collections import Counter
from dataclasses import dataclass
from io import BytesIO
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import tempfile
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from pypdf import PdfReader
from pypdf.errors import PdfReadError


UPLOAD_CHUNK_BYTES = 512 * 1024
CHUNK_CHARS = 1_600
CHUNK_OVERLAP = 180
SUPPORTED_SUFFIXES = {".txt", ".md", ".pdf", ".docx"}
WORDS = re.compile(r"\b\w+\b", re.UNICODE)
STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does", "for", "from",
    "how", "i", "in", "is", "it", "of", "on", "or", "that", "the", "this", "to", "was",
    "what", "when", "where", "which", "who", "with", "you", "your",
}


def clean_name(value):
    if not isinstance(value, str) or not value or len(value) > 200:
        raise ValueError("Each document needs a short filename.")
    path = PurePosixPath(value.replace("\\", "/"))
    if path.is_absolute() or any(part in {".", ".."} for part in path.parts):
        raise ValueError("Document filenames must be relative paths.")
    if path.suffix.lower() not in SUPPORTED_SUFFIXES:
        raise ValueError("Supported documents: TXT, Markdown, PDF, and DOCX.")
    return str(path)


def extract_text(name, raw):
    suffix = PurePosixPath(name).suffix.lower()
    try:
        if suffix in {".txt", ".md"}:
            text = raw.decode("utf-8-sig")
        elif suffix == ".pdf":
            reader = PdfReader(BytesIO(raw))
            if reader.is_encrypted:
                raise ValueError(f"{name}: encrypted PDFs are not supported.")
            text = "\n\n".join(page.extract_text() or "" for page in reader.pages)
        elif suffix == ".docx":
            with ZipFile(BytesIO(raw)) as archive:
                item = archive.getinfo("word/document.xml")
                if item.file_size > 64 * 1024 * 1024:
                    raise ValueError(f"{name}: document text is too large.")
                root = ElementTree.fromstring(archive.read(item))
            ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
            text = "\n".join(
                "".join(node.text or "" for node in paragraph.iter(f"{ns}t"))
                for paragraph in root.iter(f"{ns}p")
            )
        else:
            raise ValueError("Unsupported document type.")
    except (UnicodeError, BadZipFile, KeyError, ElementTree.ParseError, PdfReadError) as error:
        raise ValueError(f"{name}: could not extract text.") from error
    if not text.strip():
        raise ValueError(f"{name}: no selectable text found. Scanned PDFs need OCR first.")
    return text.strip()


def chunks_for(name, text):
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + CHUNK_CHARS, len(text))
        if end < len(text):
            break_at = text.rfind(" ", start + CHUNK_CHARS // 2, end)
            if break_at > start:
                end = break_at
        excerpt = text[start:end].strip()
        if excerpt:
            chunks.append((name, len(chunks) + 1, excerpt))
        if end >= len(text):
            break
        start = max(start + 1, end - CHUNK_OVERLAP)
    return tuple(chunks)


def terms(text):
    return [word for word in (match.group().lower() for match in WORDS.finditer(text))
            if len(word) > 1 and word not in STOPWORDS]


def format_chunks(chunks):
    return "\n\n".join(f"[Source: {name}, excerpt {number}]\n{excerpt}"
                       for name, number, excerpt in chunks)


@dataclass(frozen=True)
class KnowledgeSnapshot:
    documents: tuple[tuple[str, str], ...] = ()
    chunks: tuple[tuple[str, int, str], ...] = ()

    @property
    def total_chars(self):
        return sum(len(text) for _, text in self.documents)

    def relevant_context(self, query, limit=7):
        if self.total_chars <= 12_000:
            return format_chunks(self.chunks)
        query_terms = set(terms(query))
        if not query_terms:
            return ""
        document_frequency = Counter()
        indexed = []
        for chunk in self.chunks:
            counts = Counter(terms(chunk[2]))
            indexed.append((chunk, counts))
            document_frequency.update(counts.keys())
        scored = []
        for chunk, counts in indexed:
            title_terms = set(terms(chunk[0]))
            score = sum(
                (1 + math.log(1 + min(counts[word], 4))) *
                (1 + math.log((len(self.chunks) + 1) / (document_frequency[word] + 1))) +
                (2 if word in title_terms else 0)
                for word in query_terms if counts[word] or word in title_terms
            )
            if score > 0:
                scored.append((score, chunk))
        scored.sort(key=lambda item: item[0], reverse=True)
        return format_chunks(chunk for _, chunk in scored[:limit])


class KnowledgeBase:
    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.snapshot = KnowledgeSnapshot()
        if self.path and self.path.is_file():
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            if saved.get("version") != 1:
                raise ValueError("Unsupported knowledge-base version.")
            documents = tuple((clean_name(name), text) for name, text in saved["documents"])
            self.snapshot = self._make_snapshot(documents)

    @staticmethod
    def _make_snapshot(documents):
        chunks = tuple(chunk for name, text in documents for chunk in chunks_for(name, text))
        return KnowledgeSnapshot(tuple(documents), chunks)

    def replace(self, files):
        if not isinstance(files, list) or not files:
            raise ValueError("Choose at least one document.")
        documents = []
        seen = set()
        for file in files:
            if not isinstance(file, dict):
                raise ValueError("Invalid document upload.")
            name = clean_name(file.get("name"))
            if name in seen:
                raise ValueError(f"Duplicate document name: {name}")
            seen.add(name)
            encoded = file.get("data")
            if not isinstance(encoded, str):
                raise ValueError(f"{name}: missing upload data.")
            try:
                raw = base64.b64decode(encoded, validate=True)
            except binascii.Error as error:
                raise ValueError(f"{name}: invalid upload data.") from error
            documents.append((name, extract_text(name, raw)))
        return self.replace_extracted(documents)

    def replace_extracted(self, documents):
        snapshot = self._make_snapshot(tuple(documents))
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, temporary = tempfile.mkstemp(prefix="knowledge-", suffix=".json", dir=self.path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as stream:
                    json.dump({"version": 1, "documents": snapshot.documents}, stream, ensure_ascii=False)
                os.replace(temporary, self.path)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
        self.snapshot = snapshot
        return self.status()

    def clear(self):
        if self.path:
            self.path.unlink(missing_ok=True)
        self.snapshot = KnowledgeSnapshot()
        return self.status()

    def status(self):
        return {
            "type": "knowledge_status",
            "documents": [name for name, _ in self.snapshot.documents],
            "excerpts": len(self.snapshot.chunks),
            "characters": self.snapshot.total_chars,
        }


class KnowledgeUpload:
    """Collect one replacement set without changing the active knowledge base."""

    def __init__(self):
        self.documents = []
        self.names = set()
        self.name = None
        self.content = bytearray()

    def begin_file(self, value):
        if self.name is not None:
            raise ValueError("Finish the current document first.")
        name = clean_name(value)
        if name in self.names:
            raise ValueError(f"Duplicate document name: {name}")
        self.name = name
        self.content = bytearray()

    def append(self, encoded):
        if self.name is None:
            raise ValueError("Start a document first.")
        if not isinstance(encoded, str) or len(encoded) > 4 * ((UPLOAD_CHUNK_BYTES + 2) // 3):
            raise ValueError("Document chunk is too large.")
        try:
            raw = base64.b64decode(encoded, validate=True)
        except binascii.Error as error:
            raise ValueError("Invalid document chunk.") from error
        if len(raw) > UPLOAD_CHUNK_BYTES:
            raise ValueError("Document chunk is too large.")
        self.content.extend(raw)

    def finish_file(self):
        if self.name is None:
            raise ValueError("Start a document first.")
        name = self.name
        text = extract_text(name, bytes(self.content))
        self.documents.append((name, text))
        self.names.add(name)
        self.name = None
        self.content = bytearray()

    def commit(self, knowledge):
        if self.name is not None:
            raise ValueError("Finish the current document first.")
        if not self.documents:
            raise ValueError("Choose at least one document.")
        return knowledge.replace_extracted(self.documents)
