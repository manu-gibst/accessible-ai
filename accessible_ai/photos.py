"""Persistent wearable photo gallery. Files stay on the PC until removed."""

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
            item["error"] = safe_photo_error(item.get("error", ""))
            if item.get("ai_status") == "done":
                item.setdefault("share_token", secrets.token_urlsafe(32))
        for item in self.items:  # A group whose answer never finished goes back to Pending.
            group = item.get("group")
            if group and item["ai_status"] != "done":
                item.pop("group")
            owner = item.get("group_of")
            if owner and not any(other["id"] == owner and other.get("group") for other in self.items):
                item.pop("group_of")
                item.update(state="Pending", ai_status=None)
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

    def processing(self, photo_id):
        item = self.get(photo_id)
        if item["state"] != "Pending":
            raise ValueError("Only pending photos can be sent to AI.")
        item.update(state="Processing", ai_status="processing", error="")
        self._save()
        return item

    def processing_group(self, photo_ids):
        """One chat for several photos: the first photo owns the answer, the rest join it."""
        if len(set(photo_ids)) != len(photo_ids):
            raise ValueError("Each photo can be chosen once.")
        items = [self.get(photo_id) for photo_id in photo_ids]
        if any(item["state"] != "Pending" for item in items):
            raise ValueError("Only pending photos can be sent to AI.")
        owner = items[0]
        owner.update(state="Processing", ai_status="processing", error="", group=list(photo_ids))
        for member in items[1:]:
            member.update(state="Processing", ai_status="processing", error="", group_of=owner["id"])
        self._save()
        return owner

    def images(self, photo_id):
        """Full images of a photo, or of its whole group when it owns one."""
        item = self.get(photo_id)
        return [self.image(member) for member in item.get("group") or [photo_id]]

    def _members(self, item):
        return [self.get(member) for member in item.get("group", [])[1:]
                if any(other["id"] == member for other in self.items)]

    def complete_ai(self, photo_id, answer):
        item = self.get(photo_id)
        item.update(ai_status="done", answer=answer, error="")
        item.setdefault("share_token", secrets.token_urlsafe(32))
        for member in self._members(item):
            member.update(ai_status="done")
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
        if item["ai_status"] != "done":
            raise ValueError("Read the completed answer before finishing this photo.")
        item["state"] = "Finished"
        for member in self._members(item):
            member["state"] = "Finished"
        self._save()
        return item

    def fail(self, photo_id, error):
        item = self.get(photo_id)
        for member in self._members(item):
            member.pop("group_of", None)
            member.update(state="Pending", ai_status=None)
        item.pop("group", None)
        item.update(state="Pending", ai_status=None, error=safe_photo_error(error))
        self._save()
        return item

    def remove(self, photo_id):
        item = self.get(photo_id)
        doomed = [item, *self._members(item)]
        for entry in doomed:
            self.items.remove(entry)
        self._save()
        for entry in doomed:
            for suffix in (".jpg", ".thumb.jpg"):
                (self.directory / f"{entry['id']}{suffix}").unlink(missing_ok=True)
