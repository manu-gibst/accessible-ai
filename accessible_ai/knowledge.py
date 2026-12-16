"""Small, local document index for image-grounded answers."""

import asyncio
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
import shutil
import tempfile
import uuid
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from .packs import PACK_NAME, PackError, is_landscape, pack_root, read_pack
from .slide_images import render_slides


UPLOAD_CHUNK_BYTES = 512 * 1024
CHUNK_CHARS = 1_600
CHUNK_OVERLAP = 180
SUPPORTED_SUFFIXES = {".txt", ".md", ".pdf", ".docx"}
SLIDE_FOLDER = re.compile(r"[0-9a-f]{32}")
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
    if path.name != PACK_NAME and path.suffix.lower() not in SUPPORTED_SUFFIXES:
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
    decks: tuple = ()        # stored deck dicts
    references: tuple = ()   # stored reference dicts
    folder: Path | None = None  # knowledge-slides/ beside knowledge.json

    @property
    def total_chars(self):
        return sum(len(text) for _, text in self.documents)

    @property
    def empty(self):
        return not (self.documents or self.decks or self.references)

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

    def slide_image(self, deck, record):
        if not self.folder or not deck.get("folder") or not isinstance(record.get("image"), str):
            return None
        try:
            return (self.folder / deck["folder"] / record["image"]).read_bytes()
        except OSError:
            return None


def knowledge_bytes(folder):
    """Bytes a Workspace's Knowledge Base uses on disk (records plus slide pictures)."""
    folder = Path(folder)
    total = 0
    for path in [folder / "knowledge.json", *(folder / "knowledge-slides").rglob("*")]:
        try:
            if path.is_file():
                total += path.stat().st_size
        except OSError:
            pass
    return total


class KnowledgeBase:
    """One Workspace's Knowledge Base: knowledge.json plus slide pictures beside it."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.slide_root = self.path.parent / "knowledge-slides" if self.path else None
        self.snapshot = KnowledgeSnapshot(folder=self.slide_root)
        self._memory_pictures = {}  # (deck folder, file) -> JPEG when there is no path (tests)
        if self.path and self.path.is_file():
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            if saved.get("version") not in {1, 2}:
                raise ValueError("Unsupported knowledge-base version.")
            documents = tuple((clean_name(name), text) for name, text in saved["documents"])
            decks = tuple(saved.get("decks", ()))
            for deck in decks:
                if deck.get("folder") and not SLIDE_FOLDER.fullmatch(deck["folder"]):
                    raise ValueError("Invalid slide folder in the knowledge base.")
            self.snapshot = self._make_snapshot(documents, decks, tuple(saved.get("references", ())))

    def _make_snapshot(self, documents, decks=(), references=()):
        chunks = tuple(chunk for name, text in documents for chunk in chunks_for(name, text))
        return KnowledgeSnapshot(tuple(documents), chunks, tuple(decks), tuple(references),
                                 self.slide_root)

    def replace(self, files):
        """JSON upload of text documents (knowledge_replace); slides need the chunked upload."""
        if not isinstance(files, list) or not files:
            raise ValueError("Choose at least one document.")
        documents, seen = [], set()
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
            if name.lower().endswith(".pdf") and is_landscape(raw):
                raise PackError(f"{name} looks like lecture slides but has no records. "
                                "Run /_build-knowledge-pack on the folder first.")
            documents.append((name, extract_text(name, raw)))
        return self.replace_extracted(documents)

    def replace_extracted(self, documents, decks=(), references=(), pictures=None):
        """Swap in a new Knowledge Base. `decks` are packs.DeckEntry, `references` ReferenceEntry."""
        pictures = pictures or {}
        folder = uuid.uuid4().hex if decks else ""
        if folder and self.path:
            (self.slide_root / folder).mkdir(parents=True, exist_ok=True)
        stored_decks = []
        for index, deck in enumerate(decks, 1):
            records = []
            for record in deck.slides:
                name = f"{index}-{record['slide']}.jpg"
                picture = pictures.get(index, {}).get(record["slide"])
                if picture is not None:
                    if self.path:
                        (self.slide_root / folder / name).write_bytes(picture)
                    else:
                        self._memory_pictures[(folder, name)] = picture
                records.append({**record, "image": name})
            stored_decks.append({"name": deck.path, "title": deck.title, "folder": folder,
                                 "topics": list(deck.topics), "slides": records})
        stored_references = [{"name": ref.path, "title": ref.title, "summary": ref.summary,
                              "sections": list(ref.sections)} for ref in references]
        snapshot = self._make_snapshot(tuple(documents), tuple(stored_decks), tuple(stored_references))
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, temporary = tempfile.mkstemp(prefix="knowledge-", suffix=".json", dir=self.path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as stream:
                    json.dump({"version": 2, "documents": snapshot.documents, "decks": snapshot.decks,
                               "references": snapshot.references}, stream, ensure_ascii=False)
                os.replace(temporary, self.path)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
            self._remove_slide_folders(keep=folder)
        else:
            snapshot = _memory_snapshot(snapshot, self._memory_pictures)
        self.snapshot = snapshot
        return self.status()

    def _remove_slide_folders(self, keep=""):
        if self.slide_root and self.slide_root.is_dir():
            for child in self.slide_root.iterdir():
                if child.name != keep and SLIDE_FOLDER.fullmatch(child.name):
                    shutil.rmtree(child, ignore_errors=True)

    def clear(self):
        if self.path:
            self.path.unlink(missing_ok=True)
            self._remove_slide_folders()
        self._memory_pictures = {}
        self.snapshot = KnowledgeSnapshot(folder=self.slide_root)
        return self.status()

    def status(self):
        snapshot = self.snapshot
        return {
            "type": "knowledge_status",
            "documents": [name for name, _ in snapshot.documents]
                         + [deck["name"] for deck in snapshot.decks]
                         + [ref["name"] for ref in snapshot.references],
            "excerpts": len(snapshot.chunks),
            "slides": sum(len(deck["slides"]) for deck in snapshot.decks),
            "sections": sum(len(ref["sections"]) for ref in snapshot.references),
            "characters": snapshot.total_chars,
        }


def _memory_snapshot(snapshot, pictures):
    """A copy whose slide pictures come from memory (a KnowledgeBase without a path: tests).

    KnowledgeSnapshot is frozen, so object.__setattr__ gives the copy its own picture lookup.
    """
    from dataclasses import replace as replace_fields
    copy = replace_fields(snapshot)
    object.__setattr__(copy, "slide_image",
                       lambda deck, record: pictures.get((deck.get("folder", ""), record.get("image"))))
    return copy


class KnowledgeUpload:
    """Collect one replacement upload without changing the active Knowledge Base."""

    def __init__(self):
        self.documents = []  # (name, text) of TXT, Markdown and DOCX files
        self.raw = {}        # name -> bytes of PDFs and the pack file, checked at commit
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
        name, raw = self.name, bytes(self.content)
        if PurePosixPath(name).name == PACK_NAME or name.lower().endswith(".pdf"):
            self.raw[name] = raw
        else:
            self.documents.append((name, extract_text(name, raw)))
        self.names.add(name)
        self.name = None
        self.content = bytearray()

    async def commit(self, knowledge, progress=None):
        """Check the pack, render recorded slides, then replace the Knowledge Base."""
        if self.name is not None:
            raise ValueError("Finish the current document first.")
        if not self.documents and not self.raw:
            raise ValueError("Choose at least one document.")
        root = pack_root(list(self.names))
        pack_name = f"{root}{PACK_NAME}" if root is not None else None
        pdfs = {name: raw for name, raw in self.raw.items() if name != pack_name}
        decks, references, plain = await asyncio.to_thread(
            read_pack, self.raw.get(pack_name), pdfs, root or "")
        documents = list(self.documents)
        for name, raw in plain.items():
            documents.append((name, await asyncio.to_thread(extract_text, name, raw)))
        total, done, pictures = sum(len(deck.slides) for deck in decks), 0, {}
        for index, deck in enumerate(decks, 1):
            pictures[index] = await asyncio.to_thread(
                render_slides, deck.pdf, [record["slide"] for record in deck.slides])
            done += len(deck.slides)
            if progress:
                await progress({"type": "knowledge_progress", "done": done, "total": total})
        return await asyncio.to_thread(knowledge.replace_extracted, documents, decks,
                                       references, pictures)
