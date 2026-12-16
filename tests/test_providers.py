import asyncio
import io
import json
import os
import unittest
import urllib.error
from unittest.mock import AsyncMock, Mock, patch

from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from accessible_ai.openai_api import KEY_VARIABLE, OPENROUTER_KEY_VARIABLE, OpenAIAnswer
from accessible_ai.providers import HOSTED_CHOICES, ProviderSelector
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

    async def test_follow_up_replays_the_chat_in_order(self):
        turns = [{"question": "Why?", "answer": "Because"}]
        with patch("urllib.request.urlopen", return_value=reply("Then")) as opened:
            answer = await OpenAIAnswer("m").follow_up(
                "c", "s", [b"png1"], "Solve it", "First", turns, "And then?")
        self.assertEqual(answer, "Then")
        messages = json.loads(opened.call_args.args[0].data)["messages"]
        self.assertEqual([m["role"] for m in messages],
                         ["user", "assistant", "user", "assistant", "user"])
        self.assertEqual(messages[0]["content"][0]["text"], "Solve it")
        self.assertEqual(messages[0]["content"][1]["type"], "image_url")
        self.assertEqual([m["content"] for m in messages[1:]],
                         ["First", "Why?", "Because", "And then?"])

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

    async def test_openrouter_uses_its_own_url_key_model_and_name(self):
        with patch.dict(os.environ, {OPENROUTER_KEY_VARIABLE: "or-secret", KEY_VARIABLE: ""}):
            api = OpenAIAnswer.openrouter()
            self.assertTrue(api.available)
            with patch("urllib.request.urlopen", return_value=reply("Hi")) as opened:
                self.assertEqual(await api.ask(b"png-bytes", "Solve"), "Hi")
            request = opened.call_args.args[0]
            self.assertEqual(request.full_url, "https://openrouter.ai/api/v1/chat/completions")
            self.assertEqual(request.get_header("Authorization"), "Bearer or-secret")
            self.assertEqual(json.loads(request.data)["model"], "qwen/qwen4-max")
            self.assertEqual(json.loads(request.data)["max_tokens"], 8192)
            error = urllib.error.HTTPError("u", 402, "no", {}, io.BytesIO(b"{}"))
            with patch("urllib.request.urlopen", side_effect=error):
                with self.assertRaisesRegex(RuntimeError, "OpenRouter request failed .HTTP 402"):
                    await api.ask(b"image", "Solve")
        with patch.dict(os.environ, {OPENROUTER_KEY_VARIABLE: ""}):
            self.assertFalse(OpenAIAnswer.openrouter().available)

    async def test_openai_sends_no_token_cap(self):
        with patch("urllib.request.urlopen", return_value=reply("Hi")) as opened:
            await OpenAIAnswer().ask(b"image", "Solve")
        self.assertNotIn("max_tokens", json.loads(opened.call_args.args[0].data))

    async def test_demo_makes_no_request(self):
        with patch("urllib.request.urlopen") as opened:
            self.assertIn("demo", await OpenAIAnswer(demo=True).ask(b"image", "Solve"))
        opened.assert_not_called()


class SelectorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.answers = CodexAnswer()
        self.answers.codex = Mock(ask=AsyncMock(return_value="codex"))
        self.answers.claude = Mock(ask=AsyncMock(return_value="claude"))
        self.router = Mock(available=True, ask=AsyncMock(return_value="router"),
                           key_variable="OPENROUTER_API_KEY", name="OpenRouter")
        self.router.name = "OpenRouter"  # Mock(name=...) would only name the mock itself.
        self.chat = Mock()
        self.selector = ProviderSelector(self.answers, self.chat, {"openrouter": self.router})

    async def test_auto_falls_back_but_a_pinned_provider_does_not(self):
        self.answers.codex.ask.side_effect = RuntimeError("codex down")
        self.assertEqual(await self.selector.generate(b"i", "p"), "claude")
        self.selector.select("codex")
        with self.assertRaisesRegex(RuntimeError, "codex down"):
            await self.selector.generate(b"i", "p")
        self.answers.claude.ask.assert_awaited_once()

    async def test_each_choice_uses_only_its_provider(self):
        self.selector.select("openrouter")
        self.assertEqual(await self.selector.generate(b"i", "p"), "router")
        self.selector.select("claude")
        self.assertEqual(await self.selector.generate(b"i", "p"), "claude")
        self.answers.codex.ask.assert_not_awaited()

    def test_chat_backend_follows_the_choice(self):
        self.assertIs(self.selector.chat_provider(), self.chat)
        self.selector.select("openrouter")
        self.assertIs(self.selector.chat_provider(), self.router)
        self.selector.select("codex")
        self.assertIsNone(self.selector.chat_provider())

    def test_api_provider_is_labelled_with_its_model(self):
        self.router.model = "qwen/qwen4-max"
        labels = {item["id"]: item["label"] for item in self.selector.status()["providers"]}
        self.assertEqual(labels["openrouter"], "OpenRouter (qwen/qwen4-max)")
        self.assertEqual(labels["claude"], "Claude Code")

    def test_unavailable_providers_cannot_be_selected(self):
        self.router.available = False
        status = self.selector.status()
        self.assertEqual([item["id"] for item in status["providers"]],
                         ["auto", "codex", "claude", "openrouter"])
        router = next(item for item in status["providers"] if item["id"] == "openrouter")
        self.assertFalse(router["available"])
        with self.assertRaisesRegex(ValueError, "OPENROUTER_API_KEY"):
            self.selector.select("openrouter")
        with self.assertRaisesRegex(ValueError, "Unknown"):
            self.selector.select("openai")
        with self.assertRaisesRegex(ValueError, "Unknown"):
            self.selector.select("bogus")
        self.assertEqual(self.selector.selected, "auto")


class ServerMessageTests(unittest.IsolatedAsyncioTestCase):
    async def test_viewer_switches_provider_and_all_viewers_hear_it(self):
        answers = CodexAnswer(demo=True)
        selector = ProviderSelector(answers, None, {"openrouter": OpenAIAnswer.openrouter(demo=True)})
        app = Application(ResponseState(), selector, selector=selector)
        server = await serve(app.connection, "127.0.0.1", 0, process_request=app.http_request)
        url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}/ws?preview=1"
        try:
            async with connect(url) as one, connect(url) as two:
                await one.send(json.dumps({"type": "provider_set", "provider": "openrouter"}))
                for viewer in (one, two):
                    while True:
                        message = json.loads(await asyncio.wait_for(viewer.recv(), 3))
                        if message.get("type") == "provider_config":
                            break
                    self.assertEqual(message["selected"], "openrouter")
                await one.send(json.dumps({"type": "provider_set", "provider": "claude"}))
                while True:
                    message = json.loads(await asyncio.wait_for(one.recv(), 3))
                    if message.get("type") == "error":
                        break
                self.assertIn("Claude Code", message["message"])
                self.assertEqual(selector.selected, "openrouter")
        finally:
            server.close()
            await server.wait_closed()


class HostedSelectorTests(unittest.IsolatedAsyncioTestCase):
    def make(self):
        api = Mock()
        api.name, api.model, api.available = "OpenRouter", "test/model", True
        api.key_variable = "OPENROUTER_API_KEY"
        api.ask = AsyncMock(return_value="api answer")
        answers = Mock()

        async def generate(image, prompt, knowledge=None, ask=None, ask_images=None):
            return await ask(image, prompt)

        answers.generate = AsyncMock(side_effect=generate)
        selector = ProviderSelector(answers, None, {"openrouter": api},
                                    choices=HOSTED_CHOICES, default="openrouter")
        return selector, api

    def test_only_openrouter_is_offered_and_selected(self):
        selector, _ = self.make()
        status = selector.status()
        self.assertEqual(status["selected"], "openrouter")
        self.assertEqual([item["id"] for item in status["providers"]], ["openrouter"])
        self.assertTrue(status["providers"][0]["available"])

    def test_other_providers_are_refused(self):
        selector, _ = self.make()
        for choice in ("auto", "codex", "claude"):
            with self.subTest(choice=choice):
                with self.assertRaisesRegex(ValueError, "Unknown AI provider"):
                    selector.select(choice)

    async def test_requests_go_to_openrouter(self):
        selector, api = self.make()
        self.assertEqual(await selector.generate(b"image", "prompt"), "api answer")
        api.ask.assert_awaited_once_with(b"image", "prompt")

    def test_chats_use_openrouter(self):
        selector, api = self.make()
        self.assertIs(selector.chat_provider(), api)

    def test_default_must_be_offered(self):
        with self.assertRaises(ValueError):
            ProviderSelector(Mock(), None, {}, choices=("openrouter",), default="auto")


if __name__ == "__main__":
    unittest.main()
