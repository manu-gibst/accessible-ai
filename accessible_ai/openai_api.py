import asyncio
import base64
import json
import os
import urllib.error
import urllib.request
import uuid

from .claude import CHAT_IMAGE_LIMIT, DEFAULT_PROMPT, DEMO_CHAT_ANSWER

OPENAI_URL = "https://api.openai.com/v1/chat/completions"
OPENAI_MODEL = "gpt-6.1-sol"
KEY_VARIABLE = "852_OPENAI_KEY"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
# openai/gpt-6.1-sol returned HTTP 403 (provider terms) for the owner's OpenRouter account.
OPENROUTER_MODEL = "qwen/qwen4-max"
OPENROUTER_KEY_VARIABLE = "OPENROUTER_API_KEY"
# Without a cap, OpenRouter holds back credit for the model's whole output limit (65,536 tokens).
OPENROUTER_MAX_TOKENS = 8192
MAX_RESPONSE_BYTES = 4 * 1024 * 1024


def image_mime(image):
    return "image/jpeg" if image[:3] == b"\xff\xd8\xff" else "image/png"


def data_uri(image):
    return f"data:{image_mime(image)};base64,{base64.b64encode(image).decode('ascii')}"


class OpenAIAnswer:
    """Answers images through an OpenAI-compatible chat API (OpenAI, or OpenRouter).

    It is an HTTPS call and nothing is written to disk. `key_variable` names the environment
    variable that holds the API key; the key is read per request and never logged.

    It has the same chat interface as ClaudeChat, but a chat is one stateless request
    that carries every photo; the API keeps no session.
    """

    def __init__(self, model=OPENAI_MODEL, timeout=180, demo=False, url=OPENAI_URL,
                 key_variable=KEY_VARIABLE, name="OpenAI", max_tokens=None):
        self.model, self.timeout, self.demo, self.url = model or OPENAI_MODEL, timeout, demo, url
        self.key_variable, self.name, self.max_tokens = key_variable, name, max_tokens

    def api_key(self):
        return os.environ.get(self.key_variable, "").strip()

    @property
    def available(self):
        return self.demo or bool(self.api_key())

    @classmethod
    def openrouter(cls, model=None, timeout=180, demo=False):
        return cls(model or OPENROUTER_MODEL, timeout, demo, OPENROUTER_URL,
                   OPENROUTER_KEY_VARIABLE, "OpenRouter", OPENROUTER_MAX_TOKENS)

    def _request(self, images, prompt):
        content = [{"type": "text", "text": prompt or DEFAULT_PROMPT}]
        content += [{"type": "image_url", "image_url": {"url": data_uri(image)}} for image in images]
        return self._post([{"role": "user", "content": content}])

    def _post(self, messages):
        key = self.api_key()
        if not key:
            raise RuntimeError(f"{self.name} needs {self.key_variable} set on the PC.")
        payload = {"model": self.model, "messages": messages}
        if self.max_tokens:
            payload["max_tokens"] = self.max_tokens
        body = json.dumps(payload)
        request = urllib.request.Request(
            self.url, data=body.encode("utf-8"), method="POST",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = response.read(MAX_RESPONSE_BYTES)
        except urllib.error.HTTPError as error:
            detail = ""
            try:
                detail = json.loads(error.read(65536)).get("error", {}).get("message", "")
            except (ValueError, AttributeError, OSError):
                pass
            if key in detail:
                detail = ""
            raise RuntimeError(f"{self.name} request failed (HTTP {error.code}). {detail[:300]}".strip()) from None
        except urllib.error.URLError as error:
            if isinstance(error.reason, TimeoutError):
                raise TimeoutError from None
            raise RuntimeError(f"Could not reach {self.name}. Check the PC's internet connection.") from None
        try:
            text = json.loads(payload)["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise RuntimeError(f"{self.name} returned an unexpected response.") from None
        if not isinstance(text, str) or not text.strip():
            raise RuntimeError(f"{self.name} returned no answer. Check model access.")
        return text.strip()

    async def _ask(self, images, prompt):
        if self.demo:
            return DEMO_CHAT_ANSWER
        return await asyncio.wait_for(asyncio.to_thread(self._request, images, prompt), self.timeout + 5)

    async def ask(self, image, prompt):
        return await self._ask([image], prompt)

    async def ask_images(self, images, prompt):
        """One request with any number of pictures."""
        return await self._ask(list(images), prompt)

    def start_session(self):
        return str(uuid.uuid4())

    async def answer(self, chat_id, session_id, images, prompt):
        if not 1 <= len(images) <= CHAT_IMAGE_LIMIT:
            raise ValueError(f"A chat takes 1 to {CHAT_IMAGE_LIMIT} pictures.")
        if len(images) > 1:
            prompt = (f"{len(images)} images are attached, in order. Treat them as one set.\n"
                      f"{prompt or DEFAULT_PROMPT}")
        return await self._ask(images, prompt)

    async def follow_up(self, chat_id, session_id, images, first_prompt, first_answer, turns,
                        question):
        """Answers one more question. The API keeps no session, so the whole chat is replayed."""
        if self.demo:
            return DEMO_CHAT_ANSWER
        content = [{"type": "text", "text": first_prompt or DEFAULT_PROMPT}]
        content += [{"type": "image_url", "image_url": {"url": data_uri(image)}} for image in images]
        messages = [{"role": "user", "content": content},
                    {"role": "assistant", "content": first_answer}]
        for turn in turns:
            messages += [{"role": "user", "content": turn["question"]},
                         {"role": "assistant", "content": turn["answer"]}]
        messages.append({"role": "user", "content": question})
        return await asyncio.wait_for(asyncio.to_thread(self._post, messages), self.timeout + 5)

    def remove(self, chat_id):
        """Nothing is stored for an OpenAI chat."""
