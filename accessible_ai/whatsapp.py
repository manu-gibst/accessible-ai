"""Local WhatsApp answer delivery using the user's linked WhatsApp Web session."""

import asyncio
import base64
import json
import os
from pathlib import Path
import re
import unicodedata


MAX_RECIPIENTS = 5
NUMBER = re.compile(r"\+[1-9][0-9]{7,14}\Z")
DEFAULT_SKILL_SCRIPT = Path.home() / "hall17" / ".claude" / "skills" / "whatsapp" / "scripts" / "wa.js"
AUTH_VARIABLE = "ACCESSIBLE_AI_WHATSAPP_AUTH"  # LocalAuth folder for the linked session


def normalize_numbers(values):
    if not isinstance(values, list) or len(values) > MAX_RECIPIENTS:
        raise ValueError(f"Enter up to {MAX_RECIPIENTS} WhatsApp numbers with country codes.")
    result = []
    for index, value in enumerate(values, 1):
        if not isinstance(value, str):
            raise ValueError("Enter WhatsApp numbers as text, one per line.")
        normalized = unicodedata.normalize("NFKC", value)
        number = "".join(character for character in normalized
                         if not character.isspace() and character not in "().-"
                         and unicodedata.category(character) != "Cf")
        if not NUMBER.fullmatch(number):
            raise ValueError(f"Number {index} must start with + and include its country code (digits only after +).")
        if number not in result:
            result.append(number)
    return result


class WhatsAppDelivery:
    def __init__(self, path=None, send=None, skill_script=None, auth_dir=None):
        self.path = Path(path or Path(__file__).resolve().parents[1] / ".runtime" / "whatsapp-recipients.json")
        self.skill_script = Path(skill_script or os.environ.get("ACCESSIBLE_AI_WHATSAPP_SKILL", DEFAULT_SKILL_SCRIPT))
        self.auth_dir = Path(auth_dir) if auth_dir else None
        self.send = send or self._send
        self.lock = asyncio.Lock()
        self.numbers = self._load()

    def _load(self):
        try:
            return normalize_numbers(json.loads(self.path.read_text(encoding="utf-8"))["numbers"])
        except FileNotFoundError:
            return []
        except (ValueError, KeyError, TypeError, json.JSONDecodeError):
            return []

    def set_numbers(self, values):
        numbers = normalize_numbers(values)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps({"numbers": numbers}), encoding="utf-8")
            temporary.replace(self.path)
        finally:
            temporary.unlink(missing_ok=True)
        self.numbers = numbers
        return self.status()

    def status(self, available=True):
        return {"type": "whatsapp_config", "available": available, "numbers": list(self.numbers)}

    async def deliver(self, answer, notify, numbers=None, photo=None):
        recipients = list(self.numbers if numbers is None else numbers)
        if not recipients or not answer.strip():
            return
        async with self.lock:
            for number in recipients:
                if number not in self.numbers:
                    await notify({"type": "whatsapp_delivery", "number": number, "state": "skipped"})
                    continue
                await notify({"type": "whatsapp_delivery", "number": number, "state": "sending"})
                try:
                    await self.send(number, answer, photo)
                except Exception:
                    await notify({"type": "whatsapp_delivery", "number": number, "state": "failed",
                                  "message": "Delivery was not confirmed. Check the WhatsApp chat before retrying."})
                else:
                    await notify({"type": "whatsapp_delivery", "number": number, "state": "sent"})

    async def _send(self, number, answer, photo):
        if not self.skill_script.is_file():
            raise RuntimeError("WhatsApp skill sender is unavailable.")
        if not isinstance(photo, bytes) or not photo:
            raise RuntimeError("WhatsApp photo is missing.")
        helper = Path(__file__).resolve().parents[1] / "scripts" / "whatsapp_send.cjs"
        env = None if self.auth_dir is None else {**os.environ, AUTH_VARIABLE: str(self.auth_dir)}
        process = await asyncio.create_subprocess_exec(
            "node", str(helper), str(self.skill_script),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, env=env,
        )
        payload = json.dumps({"number": number, "answer": answer,
                              "photo": base64.b64encode(photo).decode("ascii")}).encode("utf-8")
        try:
            output, _ = await asyncio.wait_for(process.communicate(payload), timeout=180)
        except (TimeoutError, asyncio.CancelledError):
            if process.returncode is None:
                process.kill()
                await process.wait()
            raise
        if process.returncode != 0 or output.strip() != b'{"sent":true}':
            raise RuntimeError("WhatsApp send was not confirmed.")
