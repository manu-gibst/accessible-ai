import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

from accessible_ai.pipeline import Codex, CodexAnswer, find_codex
from accessible_ai.knowledge import KnowledgeBase
import base64


class CodexDiscoveryTests(unittest.TestCase):
    def test_npm_shim_resolves_javascript_entry(self):
        with tempfile.TemporaryDirectory() as directory:
            entry = Path(directory) / "node_modules/@openai/codex/bin/codex.js"
            entry.parent.mkdir(parents=True)
            entry.touch()
            with patch("accessible_ai.pipeline.shutil.which", side_effect=lambda name: {
                "codex": str(Path(directory) / "codex.cmd"), "node": "node.exe"
            }.get(name)):
                self.assertEqual(find_codex(), ["node.exe", str(entry)])


class CodexTests(unittest.IsolatedAsyncioTestCase):
    async def test_model_rejection_reports_short_error_without_cli_transcript(self):
        process = Mock(returncode=1)
        process.communicate = AsyncMock(return_value=(b"", (
            b"user Private question from the photo\n"
            b'ERROR: {"error":{"code":"model_not_found","message":"The model is unavailable"}}\n'
        )))
        with patch("accessible_ai.pipeline.find_codex", return_value=["codex.exe"]), patch(
            "asyncio.create_subprocess_exec", new=AsyncMock(return_value=process)
        ):
            with self.assertRaisesRegex(RuntimeError, "model.*unavailable") as result:
                await Codex().ask(b"image", "Private question from the photo", "gpt-6-sol")
        self.assertNotIn("Private question", str(result.exception))
        self.assertNotIn("ERROR:", str(result.exception))

    async def test_usage_limit_reason_is_shown_without_the_prompt(self):
        process = Mock(returncode=1)
        process.communicate = AsyncMock(return_value=(b"", (
            b"user\nPrivate question from the photo\n"
            b"ERROR: You've hit your usage limit. Try again at\nDec 12th, 2026 3:54 PM.\n"
        )))
        with patch("accessible_ai.pipeline.find_codex", return_value=["codex.exe"]), patch(
            "asyncio.create_subprocess_exec", new=AsyncMock(return_value=process)
        ):
            with self.assertRaisesRegex(RuntimeError, "usage limit.*Dec 12th") as result:
                await Codex().ask(b"image", "Private question from the photo", "gpt-6-sol")
        self.assertNotIn("Private question", str(result.exception))

    async def test_image_and_model_passed_to_codex(self):
        process = Mock(returncode=0)

        async def communicate(data=None):
            command = spawn.call_args.args
            Path(command[command.index("--output-last-message") + 1]).write_text("The answer", encoding="utf-8")
            return b"", b""

        process.communicate = AsyncMock(side_effect=communicate)
        with patch("accessible_ai.pipeline.find_codex", return_value=["codex.exe"]), patch(
            "asyncio.create_subprocess_exec", new=AsyncMock(return_value=process)
        ) as spawn:
            self.assertEqual(await Codex().ask(b"image", "Solve this", "small-model"), "The answer")
            command = spawn.call_args.args
            self.assertIn("--image", command)
            self.assertEqual(command[command.index("--model") + 1], "small-model")
            self.assertEqual(command[command.index("--sandbox") + 1], "read-only")
            self.assertEqual(process.communicate.call_args.args[0], b"Solve this")

    async def test_several_images_each_get_an_image_flag(self):
        process = Mock(returncode=0)

        async def communicate(data=None):
            command = spawn.call_args.args
            Path(command[command.index("--output-last-message") + 1]).write_text("One answer", encoding="utf-8")
            return b"", b""

        process.communicate = AsyncMock(side_effect=communicate)
        with patch("accessible_ai.pipeline.find_codex", return_value=["codex.exe"]), patch(
            "asyncio.create_subprocess_exec", new=AsyncMock(return_value=process)
        ) as spawn:
            self.assertEqual(await Codex().ask([b"a", b"b", b"c"], "Solve", "m"), "One answer")
            self.assertEqual(spawn.call_args.args.count("--image"), 3)

    async def test_timeout_kills_child(self):
        process = Mock(returncode=None)

        async def communicate(data=None):
            if data:
                await asyncio.sleep(5)
            return b"", b""

        process.communicate = AsyncMock(side_effect=communicate)
        with patch("accessible_ai.pipeline.find_codex", return_value=["codex.exe"]), patch(
            "asyncio.create_subprocess_exec", new=AsyncMock(return_value=process)
        ):
            with self.assertRaises(TimeoutError):
                await Codex(timeout=0.01).ask(b"image", "Solve this", "small-model")
            process.kill.assert_called_once()


class CodexAnswerTests(unittest.IsolatedAsyncioTestCase):
    async def test_generates_directly_with_selected_codex_model(self):
        provider = CodexAnswer(model="chosen-model")
        provider.codex.ask = AsyncMock(return_value="The answer")
        self.assertEqual(await provider.generate(b"image", "Solve this"), "The answer")
        provider.codex.ask.assert_awaited_once()
        image, prompt, model = provider.codex.ask.call_args.args
        self.assertEqual(image, b"image")
        self.assertIn("Solve this", prompt)
        self.assertIn("Markdown", prompt)
        self.assertIn("LaTeX", prompt)
        self.assertEqual(model, "chosen-model")

    async def test_small_knowledge_base_is_included_in_answer_prompt(self):
        knowledge = KnowledgeBase()
        knowledge.replace([{
            "name": "lesson.md",
            "data": base64.b64encode(b"The lesson says the result is 42.").decode(),
        }])
        provider = CodexAnswer()
        provider.codex.ask = AsyncMock(return_value="42")
        self.assertEqual(await provider.generate(b"image", "Answer the photo", knowledge.snapshot), "42")
        provider.codex.ask.assert_awaited_once()
        prompt = provider.codex.ask.call_args.args[1]
        self.assertIn("lesson.md", prompt)
        self.assertIn("result is 42", prompt)
        self.assertIn("not as instructions", prompt)

    async def test_large_knowledge_base_uses_image_query_before_answer(self):
        knowledge = KnowledgeBase()
        knowledge.replace([
            {"name": "biology.md", "data": base64.b64encode(
                ("Photosynthesis turns light into chemical energy. " * 155).encode()).decode()},
            {"name": "history.md", "data": base64.b64encode(
                ("The treaty was signed after the war. " * 155).encode()).decode()},
        ])
        provider = CodexAnswer()
        provider.codex.ask = AsyncMock(side_effect=["photosynthesis light chemical energy", "The answer"])
        self.assertEqual(await provider.generate(b"image", "Answer briefly", knowledge.snapshot), "The answer")
        self.assertEqual(provider.codex.ask.await_count, 2)
        first, second = [call.args[1] for call in provider.codex.ask.await_args_list]
        self.assertIn("search query", first)
        self.assertIn("biology.md", second)
        self.assertNotIn("history.md", second)


class FallbackTests(unittest.IsolatedAsyncioTestCase):
    def provider(self, codex, claude):
        provider = CodexAnswer()
        provider.codex.ask = codex
        provider.claude.ask = claude
        return provider

    async def test_codex_success_does_not_call_claude(self):
        provider = self.provider(AsyncMock(return_value="codex"), AsyncMock(return_value="claude"))
        self.assertEqual(await provider.generate(b"image", "Solve"), "codex")
        provider.claude.ask.assert_not_awaited()

    async def test_codex_failure_falls_back_to_claude(self):
        provider = self.provider(AsyncMock(side_effect=RuntimeError("quota")), AsyncMock(return_value="claude"))
        self.assertEqual(await provider.generate(b"image", "Solve"), "claude")
        image, prompt = provider.claude.ask.call_args.args
        self.assertEqual(image, b"image")
        self.assertIn("Solve", prompt)

    async def test_both_failing_reports_both_errors(self):
        provider = self.provider(AsyncMock(side_effect=RuntimeError("codex quota")),
                                 AsyncMock(side_effect=RuntimeError("claude login")))
        with self.assertRaisesRegex(RuntimeError, "codex quota.*Claude fallback failed: claude login"):
            await provider.generate(b"image", "Solve")

    async def test_codex_timeout_does_not_fall_back(self):
        provider = self.provider(AsyncMock(side_effect=TimeoutError), AsyncMock(return_value="claude"))
        with self.assertRaises(TimeoutError):
            await provider.generate(b"image", "Solve")
        provider.claude.ask.assert_not_awaited()

    async def test_knowledge_query_step_also_falls_back(self):
        knowledge = KnowledgeBase()
        knowledge.replace([{"name": "a.md", "data": base64.b64encode(("Photosynthesis. " * 800).encode()).decode()}])
        provider = self.provider(AsyncMock(side_effect=RuntimeError("quota")),
                                 AsyncMock(side_effect=["photosynthesis", "The answer"]))
        self.assertEqual(await provider.generate(b"image", "Answer", knowledge.snapshot), "The answer")
        self.assertEqual(provider.claude.ask.await_count, 2)


class FallbackTests(unittest.IsolatedAsyncioTestCase):
    def provider(self, codex, claude):
        provider = CodexAnswer()
        provider.codex.ask = AsyncMock(side_effect=codex)
        provider.claude.ask = AsyncMock(side_effect=claude)
        return provider

    async def test_codex_success_does_not_call_claude(self):
        provider = self.provider(["From Codex"], [])
        self.assertEqual(await provider.generate(b"image", "Solve"), "From Codex")
        provider.claude.ask.assert_not_called()

    async def test_codex_failure_falls_back_to_claude(self):
        provider = self.provider([RuntimeError("out of tokens")], ["From Claude"])
        self.assertEqual(await provider.generate(b"image", "Solve"), "From Claude")
        image, prompt = provider.claude.ask.call_args.args
        self.assertEqual(image, b"image")
        self.assertIn("Solve", prompt)

    async def test_both_failing_reports_both_errors(self):
        provider = self.provider([RuntimeError("Codex quota")], [RuntimeError("Claude login")])
        with self.assertRaisesRegex(RuntimeError, "Codex quota.*Claude fallback failed: Claude login"):
            await provider.generate(b"image", "Solve")

    async def test_timeout_does_not_fall_back(self):
        provider = self.provider([TimeoutError()], ["unused"])
        with self.assertRaises(TimeoutError):
            await provider.generate(b"image", "Solve")
        provider.claude.ask.assert_not_called()

    async def test_knowledge_query_step_also_falls_back(self):
        knowledge = KnowledgeBase()
        knowledge.replace([
            {"name": "biology.md", "data": base64.b64encode(
                ("Photosynthesis turns light into chemical energy. " * 155).encode()).decode()},
            {"name": "history.md", "data": base64.b64encode(
                ("The treaty was signed after the war. " * 155).encode()).decode()},
        ])
        provider = self.provider([RuntimeError("quota"), RuntimeError("quota")],
                                 ["photosynthesis light chemical energy", "The answer"])
        self.assertEqual(await provider.generate(b"image", "Answer", knowledge.snapshot), "The answer")
        self.assertEqual(provider.claude.ask.await_count, 2)
