"""Knowledge Packs: records written by a person's own Claude, checked here before use.

A pack is a folder of PDFs with one knowledge-pack.json at its top. The server never asks a
model to read the PDFs (ADR 0001); it checks the records against the uploaded files instead.
"""

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
from io import BytesIO
import json
from pathlib import Path, PurePosixPath

from pypdf import PdfReader
from pypdf.errors import PdfReadError

PACK_NAME = "knowledge-pack.json"
PACK_FORMAT = 1
LANDSCAPE_RATIO = 1.2
SLIDE_LISTS = ("equations", "concepts", "synonyms", "questions")
SECTION_LISTS = ("keywords", "synonyms", "questions")
REBUILD = "Run /_build-knowledge-pack on the folder again."


class PackError(ValueError):
    """The upload does not match its pack; the message names the file and the fix."""


@dataclass
class DeckEntry:
    path: str
    title: str
    topics: list
    slides: list
    pdf: object  # the PDF's bytes or a path to it (an upload spools PDFs to disk)


@dataclass
class ReferenceEntry:
    path: str
    title: str
    summary: str
    sections: list


def pack_root(names):
    found = [name for name in names if PurePosixPath(name).name == PACK_NAME]
    if not found:
        return None
    if len(found) > 1:
        raise PackError(f"Upload one folder with one {PACK_NAME} at its top.")
    parts = PurePosixPath(found[0]).parts
    top = {PurePosixPath(name).parts[0] for name in names if len(PurePosixPath(name).parts) > 1}
    if len(parts) == 1:
        return ""
    if len(parts) == 2 and top == {parts[0]}:
        return parts[0] + "/"
    raise PackError(f"Put {PACK_NAME} at the top of the folder you upload, then upload that folder.")


def _reader(raw, path):
    try:
        reader = PdfReader(BytesIO(raw))
    except (PdfReadError, ValueError) as error:
        raise PackError(f"{path} could not be read as a PDF.") from error
    if reader.is_encrypted:
        raise PackError(f"{path}: encrypted PDFs are not supported.")
    return reader


def is_landscape(raw):
    try:
        pages = PdfReader(BytesIO(raw)).pages
        wide = 0
        for page in pages:
            width, height = float(page.mediabox.width), float(page.mediabox.height)
            if page.rotation % 180:  # pypdf resolves an indirect /Rotate
                width, height = height, width
            wide += height > 0 and width / height >= LANDSCAPE_RATIO
        return bool(pages) and wide / len(pages) >= 0.6
    except (PdfReadError, ValueError, KeyError, TypeError):
        return False


def load_pdf(source):
    """One PDF's bytes; `source` is bytes or a path, so an upload holds one PDF at a time."""
    return source if isinstance(source, (bytes, bytearray)) else Path(source).read_bytes()


def page_texts(raw):
    return [(page.extract_text() or "").strip() for page in PdfReader(BytesIO(raw)).pages]


def _text(value, path, field, required=False):
    if value is None and not required:
        return ""
    if not isinstance(value, str) or (required and not value.strip()):
        raise PackError(f"{path}: {field} must be text. {REBUILD}")
    return " ".join(value.split())


def _strings(value, path, field):
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise PackError(f"{path}: {field} must be a list of text. {REBUILD}")
    return [" ".join(item.split()) for item in value if item.strip()]


def _page(value, pages, path, what):
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= pages:
        raise PackError(f"{path}: {what} {value} is not a page of this PDF. {REBUILD}")
    return value


def _deck(entry, path, pdf, pages):
    slides, seen = [], set()
    for item in entry.get("slides") or []:
        if not isinstance(item, dict):
            raise PackError(f"{path}: every slide record must be an object. {REBUILD}")
        number = _page(item.get("slide"), pages, path, "slide")
        if number in seen:
            raise PackError(f"{path}: slide {number} is recorded twice. {REBUILD}")
        seen.add(number)
        record = {"slide": number, "title": _text(item.get("title"), path, "title", True),
                  "text": _text(item.get("text"), path, "text"),
                  "visual": _text(item.get("visual"), path, "visual")}
        record.update({name: _strings(item.get(name), path, name) for name in SLIDE_LISTS})
        slides.append(record)
    if not slides:
        raise PackError(f"{path}: a Slide Deck needs at least one slide record. {REBUILD}")
    slides.sort(key=lambda record: record["slide"])
    topics = []
    for item in entry.get("topics") or []:
        if not isinstance(item, dict):
            raise PackError(f"{path}: every topic must be an object. {REBUILD}")
        first = _page(item.get("first"), pages, path, "slide")
        last = _page(item.get("last"), pages, path, "slide")
        if first > last:
            raise PackError(f"{path}: a topic ends before it starts. {REBUILD}")
        topics.append({"title": _text(item.get("title"), path, "topic title", True),
                       "first": first, "last": last,
                       "summary": _text(item.get("summary"), path, "topic summary")})
    if not topics:
        topics = [{"title": slides[0]["title"], "first": slides[0]["slide"],
                   "last": slides[-1]["slide"], "summary": ""}]
    return DeckEntry(path, _text(entry.get("title"), path, "title", True), topics, slides, pdf)


def _reference(entry, path, raw, texts):
    sections = []
    for item in entry.get("sections") or []:
        if not isinstance(item, dict):
            raise PackError(f"{path}: every section record must be an object. {REBUILD}")
        first = _page(item.get("first_page"), len(texts), path, "page")
        last = _page(item.get("last_page"), len(texts), path, "page")
        if first > last:
            raise PackError(f"{path}: a section ends before it starts. {REBUILD}")
        transcription = item.get("transcription") or {}
        if not isinstance(transcription, dict):
            raise PackError(f"{path}: transcription must map page numbers to text. {REBUILD}")
        parts, transcribed = [], False
        for number in range(first, last + 1):
            if texts[number - 1]:
                parts.append(texts[number - 1])
                continue
            written = transcription.get(str(number))
            if not isinstance(written, str) or not written.strip():
                raise PackError(f"{path} page {number} has no text layer and no transcription. {REBUILD}")
            parts.append(written.strip())
            transcribed = True
        record = {"title": _text(item.get("title"), path, "title", True), "first_page": first,
                  "last_page": last, "summary": _text(item.get("summary"), path, "summary"),
                  "text": "\n\n".join(parts), "transcribed": transcribed}
        record.update({name: _strings(item.get(name), path, name) for name in SECTION_LISTS})
        sections.append(record)
    if not sections:
        raise PackError(f"{path}: a Reference Document needs at least one section record. {REBUILD}")
    return ReferenceEntry(path, _text(entry.get("title"), path, "title", True),
                          _text(entry.get("summary"), path, "summary"), sections)


def read_pack(pack, pdfs, root):
    """(decks, references, plain PDFs) for one upload; raises PackError on any mismatch.

    `pdfs` maps each uploaded path to its bytes or to a file holding them; the returned decks
    and plain PDFs keep that same value, so only one PDF is read into memory at a time.
    """
    entries = {}
    if pack is not None:
        try:
            data = json.loads(pack.decode("utf-8-sig"))
        except (UnicodeError, ValueError) as error:
            raise PackError(f"{PACK_NAME} is not valid JSON. {REBUILD}") from error
        if not isinstance(data, dict) or data.get("format") != PACK_FORMAT:
            raise PackError(f"This {PACK_NAME} was made by a different version of the skill. "
                            "Download the skill again from Settings and rebuild.")
        if not isinstance(data.get("files"), list):
            raise PackError(f"{PACK_NAME} has no files list. {REBUILD}")
        for entry in data["files"]:
            if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
                raise PackError(f"{PACK_NAME} has a file entry without a path. {REBUILD}")
            relative = entry["path"].replace("\\", "/").lstrip("/")
            if relative in entries:
                raise PackError(f"{relative} is listed twice in {PACK_NAME}. {REBUILD}")
            entries[relative] = entry
    decks, references = [], []
    for relative, entry in entries.items():
        path = root + relative
        source = pdfs.get(path)
        if source is None:
            raise PackError(f"{relative} is listed in {PACK_NAME} but was not uploaded.")
        with _named(relative):
            raw = load_pdf(source)
            if entry.get("sha256") != hashlib.sha256(raw).hexdigest():
                raise PackError(f"{relative} changed after the pack was built. Run /_build-knowledge-pack "
                                "on the folder again; it re-reads only changed files.")
            reader = _reader(raw, relative)
            if entry.get("kind") == "slides":
                deck = _deck(entry, relative, source, len(reader.pages))
                deck.path = path
                decks.append(deck)
            elif entry.get("kind") == "document":
                reference = _reference(entry, relative, raw, page_texts(raw))
                reference.path = path
                references.append(reference)
            else:
                raise PackError(f"{relative}: kind must be \"slides\" or \"document\". {REBUILD}")
    plain = {}
    for path, source in pdfs.items():
        if path[len(root):] in entries:
            continue
        with _named(path[len(root):]):
            landscape = is_landscape(load_pdf(source))
        if landscape:
            raise PackError(f"{path[len(root):]} looks like lecture slides but has no records. "
                            "Run /_build-knowledge-pack on the folder first.")
        plain[path] = source
    return decks, references, plain


@contextmanager
def _named(path):
    """Any unexpected error in one file's work becomes a PackError naming that file.

    pypdf reads lazily, so errors can surface late; their text (or an OSError's server path)
    never reaches the page.
    """
    try:
        yield
    except PackError:
        raise
    except Exception as error:
        raise PackError(f"{path} could not be read as a PDF.") from error
