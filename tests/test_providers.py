import asyncio
import io
import json
import os
import unittest
import urllib.error
from unittest.mock import AsyncMock, Mock, patch

from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from accessible_ai.openai_api import OpenAIAnswer, KEY_VARIABLE
from accessible_ai.providers import ProviderSelector
from accessible_ai.pipeline import CodexAnswer
from accessible_ai.server import Application
from accessible_ai.state import ResponseState

SECRET = "sk-test-secret-value"


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def reply(text):
    return FakeResponse(json.dumps({"choices": [{"message": {"content": text}}]}).encode())


class OpenAITests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        patcher = patch.dict(os.environ, {KEY_VARIABLE: SECRET})
        patcher.start()
        self.addCleanup(patcher.stop)

    async def test_request_carries_key_model_prompt_and_every_image(self):
        with patch("urllib.request.urlopen", return_value=reply(" The answer ")) as opened:
            answer = await OpenAIAnswer("test-model").answer("c", "s", [b"\xff\xd8\xff1", b"\x89PNG2"], "Solve")
        self.assertEqual(answer, "The answer")
        request = opened.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), f"Bearer {SECRET}")
        body = json.loads(request.data)
        self.assertEqual(body["model"], "test-model")
        parts = body["messages"][0]["content"]
        self.assertIn("Solve", parts[0]["text"])
        urls = [part["image_url"]["url"] for part in parts[1:]]
        self.assertTrue(urls[0].startswith("data:image/jpeg;base64,"))
        self.assertTrue(urls[1].startswith("data:image/png;base64,"))

    async def test_http_error_is_reported_without_the_key(self):
        error = urllib.error.HTTPError("u", 401, "no", {}, io.BytesIO(
            json.dumps({"error": {"message": f"Bad key {SECRET}"}}).encode()))
        with patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaises(RuntimeError) as caught:
                await OpenAIAnswer().ask(b"image", "Solve")
        self.assertIn("HTTP 401", str(caught.exception))
        self.assertNotIn(SECRET, str(caught.exception))

    async def test_timeout_and_missing_key_and_bad_payload(self):
        with patch("urllib.request.urlopen", side_effect=urllib.error.URLError(TimeoutError())):
            with self.assertRaises(TimeoutError):
                await OpenAIAnswer().ask(b"image", "Solve")
        with patch("urllib.request.urlopen", return_value=FakeResponse(b"{}")):
            with self.assertRaisesRegex(RuntimeError, "unexpected"):
                await OpenAIAnswer().ask(b"image", "Solve")
        with patch.dict(os.environ, {KEY_VARIABLE: ""}):
            self.assertFalse(OpenAIAnswer().available)
            with self.assertRaisesRegex(RuntimeError, KEY_VARIABLE):
                await OpenAIAnswer().ask(b"image", "Solve")

    async def test_demo_makes_no_request(self):
        with patch("urllib.request.urlopen") as opened:
            self.assertIn("demo", await OpenAIAnswer(demo=True).ask(b"image", "Solve"))
        opened.assert_not_called()


class SelectorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.answers = CodexAnswer()
        self.answers.codex = Mock(ask=AsyncMock(return_value="codex"))
        self.answers.claude = Mock(ask=AsyncMock(return_value="claude"))
        self.openai = Mock(available=True, ask=AsyncMock(return_value="openai"))
        self.chat = Mock()
        self.selector = ProviderSelector(self.answers, self.chat, self.openai)

    async def test_auto_falls_back_but_a_pinned_provider_does_not(self):
        self.answers.codex.ask.side_effect = RuntimeError("codex down")
        self.assertEqual(await self.selector.generate(b"i", "p"), "claude")
        self.selector.select("codex")
        with self.assertRaisesRegex(RuntimeError, "codex down"):
            await self.selector.generate(b"i", "p")
        self.answers.claude.ask.assert_awaited_once()

    async def test_each_choice_uses_only_its_provider(self):
        self.selector.select("openai")
        self.assertEqual(await self.selector.generate(b"i", "p"), "openai")
        self.selector.select("claude")
        self.assertEqual(await self.selector.generate(b"i", "p"), "claude")
        self.answers.codex.ask.assert_not_awaited()

    def test_chat_backend_follows_the_choice(self):
        self.assertIs(self.selector.chat_provider(), self.chat)
        self.selector.select("openai")
        self.assertIs(self.selector.chat_provider(), self.openai)
        self.selector.select("codex")
        self.assertIsNone(self.selector.chat_provider())

    def test_unavailable_providers_cannot_be_selected(self):
        self.openai.available = False
        status = self.selector.status()
        openai = next(item for item in status["providers"] if item["id"] == "openai")
        self.assertFalse(openai["available"])
        with self.assertRaisesRegex(ValueError, "852_OPENAI_KEY"):
            self.selector.select("openai")
        with self.assertRaisesRegex(ValueError, "Unknown"):
            self.selector.select("bogus")
        self.assertEqual(self.selector.selected, "auto")


class ServerMessageTests(unittest.IsolatedAsyncioTestCase):
    async def test_viewer_switches_provider_and_all_viewers_hear_it(self):
        answers = CodexAnswer(demo=True)
        selector = ProviderSelector(answers, None, OpenAIAnswer(demo=True))
        app = Application(ResponseState(), selector, selector=selector)
        server = await serve(app.connection, "127.0.0.1", 0, process_request=app.http_request)
        url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}/ws?preview=1"
        try:
            async with connect(url) as one, connect(url) as two:
                await one.send(json.dumps({"type": "provider_set", "provider": "openai"}))
                for viewer in (one, two):
                    while True:
                        message = json.loads(await asyncio.wait_for(viewer.recv(), 3))
                        if message.get("type") == "provider_config":
                            break
                    self.assertEqual(message["selected"], "openai")
                await one.send(json.dumps({"type": "provider_set", "provider": "claude"}))
                while True:
                    message = json.loads(await asyncio.wait_for(one.recv(), 3))
                    if message.get("type") == "error":
                        break
                self.assertIn("Claude Code", message["message"])
                self.assertEqual(selector.selected, "openai")
        finally:
            server.close()
            await server.wait_closed()


if __name__ == "__main__":
    unittest.main()
