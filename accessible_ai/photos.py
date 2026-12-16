"""Persistent photo gallery. Files stay on the PC until removed."""

import base64
from datetime import datetime, timezone
from io import BytesIO
import json
import os
from pathlib import Path
import re
import secrets
import hmac
from uuid import uuid4

from PIL import Image


MAX_CHAT_PHOTOS = 8
MAX_FOLLOW_UPS = 20


def safe_photo_error(error):
    if error.startswith("Codex failed:"):
        return "Previous Codex request failed. Try liking this photo again."
    return error


class PhotoStore:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.index = self.directory / "index.json"
        self.items = json.loads(self.index.read_text(encoding="utf-8")) if self.index.exists() else []
        for item in self.items:
            if item["state"] == "Processing" and item["ai_status"] == "processing":
                item["state"] = "Pending"
                item["ai_status"] = None
                for key in ("photo_ids", "session_id", "merged_into", "turns"):
                    item.pop(key, None)
            item.pop("pending_question", None)  # A follow-up cut short by a restart is dropped.
            item["error"] = safe_photo_error(item.get("error", ""))
            if item.get("ai_status") == "done":
                item.setdefault("share_token", secrets.token_urlsafe(32))
        self._save()

    def _save(self):
        temporary = self.index.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.items, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, self.index)

    def list(self):
        return [dict({key: value for key, value in item.items() if key != "share_token"}, thumbnail=base64.b64encode(
            (self.directory / f"{item['id']}.thumb.jpg").read_bytes()).decode("ascii"))
            for item in reversed(self.items)]

    def get(self, photo_id):
        item = next((item for item in self.items if item["id"] == photo_id), None)
        if item is None:
            raise ValueError("Photo not found.")
        return item

    def image(self, photo_id):
        self.get(photo_id)
        return (self.directory / f"{photo_id}.jpg").read_bytes()

    def add(self, normalized_png):
        photo_id = uuid4().hex
        with Image.open(BytesIO(normalized_png)) as image:
            full = BytesIO()
            image.convert("RGB").save(full, "JPEG", quality=90)
            image.thumbnail((360, 360))
            thumb = BytesIO()
            image.convert("RGB").save(thumb, "JPEG", quality=72)
        (self.directory / f"{photo_id}.jpg").write_bytes(full.getvalue())
        (self.directory / f"{photo_id}.thumb.jpg").write_bytes(thumb.getvalue())
        item = {"id": photo_id, "created_at": datetime.now(timezone.utc).isoformat(),
                "state": "Pending", "ai_status": None, "answer": "", "error": ""}
        self.items.append(item)
        self._save()
        return item

    def processing(self, photo_id, session_id=None):
        item = self.get(photo_id)
        if item["state"] != "Pending":
            raise ValueError("Only pending photos can be sent to AI.")
        item.update(state="Processing", ai_status="processing", error="")
        if session_id:
            item["session_id"] = session_id
        self._save()
        return item

    def processing_group(self, photo_ids, session_id):
        """Several pending photos become one chat held by the first photo."""
        if not isinstance(photo_ids, list) or not 2 <= len(photo_ids) <= MAX_CHAT_PHOTOS                 or len(set(photo_ids)) != len(photo_ids):
            raise ValueError(f"Choose 2 to {MAX_CHAT_PHOTOS} different photos.")
        items = [self.get(photo_id) for photo_id in photo_ids]
        if any(item["state"] != "Pending" for item in items):
            raise ValueError("Only pending photos can be sent to AI.")
        host = items[0]
        for item in items:
            item.update(state="Processing", ai_status="processing", error="")
        host.update(photo_ids=list(photo_ids), session_id=session_id)
        for item in items[1:]:
            item["merged_into"] = host["id"]
        self._save()
        return host

    def _members(self, host):
        return [self.get(photo_id) for photo_id in host.get("photo_ids", [])[1:]
                if any(item["id"] == photo_id for item in self.items)]

    def complete_ai(self, photo_id, answer, knowledge_ids=(), knowledge_generation=""):
        """knowledge_ids are positions in the Knowledge Base of knowledge_generation."""
        item = self.get(photo_id)
        item.update(ai_status="done", answer=answer, error="", knowledge_ids=list(knowledge_ids),
                    knowledge_generation=knowledge_generation)
        for member in self._members(item):
            member.update(state="Finished", ai_status="done", error="")
        item.setdefault("share_token", secrets.token_urlsafe(32))
        self._save()
        return item

    def begin_follow_up(self, photo_id, question):
        """Marks a finished chat as waiting for the answer to one more question."""
        item = self.get(photo_id)
        if item.get("merged_into") or item["ai_status"] != "done":
            raise ValueError("Ask follow-up questions after the first answer is ready.")
        if item.get("pending_question"):
            raise ValueError("Wait for the current answer to finish.")
        if len(item.get("turns", [])) >= MAX_FOLLOW_UPS:
            raise ValueError(f"A chat takes at most {MAX_FOLLOW_UPS} follow-up questions. Start a new chat.")
        item.update(pending_question=question, error="")
        self._save()
        return item

    def complete_follow_up(self, photo_id, answer):
        item = self.get(photo_id)
        question = item.pop("pending_question", "")
        item.setdefault("turns", []).append({
            "question": question, "answer": answer,
            "at": datetime.now(timezone.utc).isoformat()})
        item["error"] = ""
        self._save()
        return item

    def fail_follow_up(self, photo_id, error):
        item = self.get(photo_id)
        item.pop("pending_question", None)
        item["error"] = safe_photo_error(error)
        self._save()
        return item

    def shared(self, token):
        if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            raise ValueError("Photo not found.")
        item = next((item for item in self.items
                     if item.get("ai_status") == "done" and
                     hmac.compare_digest(item.get("share_token", ""), token)), None)
        if item is None:
            raise ValueError("Photo not found.")
        return item

    def shared_image(self, token):
        item = self.shared(token)
        return (self.directory / f"{item['id']}.jpg").read_bytes()

    def mark_finished(self, photo_id):
        item = self.get(photo_id)
        if item.get("merged_into"):
            raise ValueError("Finish the chat's first photo instead.")
        if item["ai_status"] != "done":
            raise ValueError("Read the completed answer before finishing this photo.")
        item["state"] = "Finished"
        self._save()
        return item

    def fail(self, photo_id, error):
        item = self.get(photo_id)
        for member in self._members(item):
            member.update(state="Pending", ai_status=None, error=safe_photo_error(error))
            member.pop("merged_into", None)
        for key in ("photo_ids", "session_id"):
            item.pop(key, None)
        item.update(state="Pending", ai_status=None, error=safe_photo_error(error))
        self._save()
        return item

    def remove(self, photo_id):
        item = self.get(photo_id)
        if item.get("merged_into"):
            raise ValueError("This photo belongs to a multi-photo chat. Remove the chat instead.")
        removed = [item] + self._members(item)
        for gone in removed:
            self.items.remove(gone)
        self._save()
        for gone in removed:
            for suffix in (".jpg", ".thumb.jpg"):
                (self.directory / f"{gone['id']}{suffix}").unlink(missing_ok=True)
