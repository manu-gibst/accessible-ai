import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

from accessible_ai.claude import Claude, ClaudeChat, find_claude


class DiscoveryTests(unittest.TestCase):
    def test_npm_shim_resolves_bundled_native_executable(self):
        with tempfile.TemporaryDirectory() as directory:
            native = Path(directory) / "node_modules/@anthropic-ai/claude-code/bin/claude.exe"
            native.parent.mkdir(parents=True)
            native.touch()
            with patch("shutil.which", side_effect=lambda name: str(Path(directory) / "claude.cmd") if name == "claude" else None):
                self.assertEqual(find_claude(), [str(native)])

    def test_legacy_npm_shim_resolves_javascript_entry(self):
        with tempfile.TemporaryDirectory() as directory:
            entry = Path(directory) / "node_modules/@anthropic-ai/claude-code/cli.js"
            entry.parent.mkdir(parents=True)
            entry.touch()
            def which(name):
                return {"claude": str(Path(directory) / "claude.cmd"), "node": "node.exe"}.get(name)
            with patch("shutil.which", side_effect=which):
                self.assertEqual(find_claude(), ["node.exe", str(entry)])


class ClaudeTests(unittest.IsolatedAsyncioTestCase):
    async def test_success_uses_image_read_and_plain_result(self):
        process = Mock(returncode=0)
        process.communicate = AsyncMock(return_value=(json.dumps({"result": "The answer", "is_error": False}).encode(), b""))
        with patch("accessible_ai.claude.find_claude", return_value=["claude.exe"]), patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=process)) as spawn:
            self.assertEqual(await Claude().generate(b"image", "Solve it"), "The answer")
            command = spawn.call_args.args
            self.assertEqual(command[command.index("--tools") + 1], "Read")
            self.assertEqual(command[command.index("--model") + 1], "claude-opus-5-5")
            self.assertEqual(command[command.index("--effort") + 1], "medium")
            self.assertEqual(command[command.index("--model") + 1], "claude-opus-5-5")
            self.assertEqual(command[command.index("--effort") + 1], "medium")
            self.assertIn("Read the image at", process.communicate.call_args.args[0].decode())

    async def test_cli_error_is_not_treated_as_answer(self):
        process = Mock(returncode=0)
        process.communicate = AsyncMock(return_value=(b'{"is_error":true,"result":"Login required"}', b""))
        with patch("accessible_ai.claude.find_claude", return_value=["claude.exe"]), patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=process)):
            with self.assertRaisesRegex(RuntimeError, "Login required"):
                await Claude().generate(b"image", "Solve it")

    async def test_timeout_kills_and_reaps_child(self):
        process = Mock(returncode=None)
        async def communicate(data=None):
            if data:
                await asyncio.sleep(5)
            return b"", b""
        process.communicate = AsyncMock(side_effect=communicate)
        with patch("accessible_ai.claude.find_claude", return_value=["claude.exe"]), patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=process)):
            with self.assertRaises(TimeoutError):
                await Claude(timeout=0.01).generate(b"image", "Solve it")
            process.kill.assert_called_once()


class ClaudeChatTests(unittest.IsolatedAsyncioTestCase):
    SESSION = "11111111-1111-4111-8111-111111111111"
    CHAT = "a" * 32

    async def run_answer(self, directory, images):
        process = Mock(returncode=0)
        process.communicate = AsyncMock(return_value=(json.dumps({"result": "Both"}).encode(), b""))
        chat = ClaudeChat(directory)
        with patch("accessible_ai.claude.find_claude", return_value=["claude.exe"]), patch(
                "asyncio.create_subprocess_exec", new=AsyncMock(return_value=process)) as spawn:
            answer = await chat.answer(self.CHAT, self.SESSION, images, "Compare")
        return answer, spawn, process

    async def test_first_turn_saves_every_picture_and_starts_a_named_session(self):
        with tempfile.TemporaryDirectory() as directory:
            answer, spawn, process = await self.run_answer(directory, [b"one", b"two"])
            self.assertEqual(answer, "Both")
            command = spawn.call_args.args
            self.assertEqual(command[command.index("--session-id") + 1], self.SESSION)
            self.assertNotIn("--no-session-persistence", command)
            folder = Path(directory) / self.CHAT
            self.assertEqual(spawn.call_args.kwargs["cwd"], str(folder))
            self.assertEqual((folder / "picture-2.jpg").read_bytes(), b"two")
            prompt = process.communicate.call_args.args[0].decode()
            self.assertIn("all 2 images", prompt)
            self.assertIn("picture-1.jpg, picture-2.jpg", prompt)
            self.assertIn("Compare", prompt)

    async def test_rejects_bad_ids_and_too_many_pictures(self):
        with tempfile.TemporaryDirectory() as directory:
            chat = ClaudeChat(directory)
            with self.assertRaises(ValueError):
                await chat.answer("../escape", self.SESSION, [b"x"], "")
            with self.assertRaises(ValueError):
                await chat.answer(self.CHAT, "not-a-uuid", [b"x"], "")
            with self.assertRaises(ValueError):
                await chat.answer(self.CHAT, self.SESSION, [b"x"] * 9, "")

    async def test_remove_deletes_the_chat_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            await self.run_answer(directory, [b"one"])
            ClaudeChat(directory).remove(self.CHAT)
            self.assertFalse((Path(directory) / self.CHAT).exists())


class ClaudeFollowUpTests(unittest.IsolatedAsyncioTestCase):
    SESSION = ClaudeChatTests.SESSION
    CHAT = ClaudeChatTests.CHAT

    async def test_follow_up_resumes_the_same_session_in_the_chat_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / self.CHAT).mkdir()
            process = Mock(returncode=0)
            process.communicate = AsyncMock(return_value=(json.dumps({"result": "More"}).encode(), b""))
            chat = ClaudeChat(directory)
            with patch("accessible_ai.claude.find_claude", return_value=["claude.exe"]), patch(
                    "asyncio.create_subprocess_exec", new=AsyncMock(return_value=process)) as spawn:
                answer = await chat.follow_up(self.CHAT, self.SESSION, [b"x"], "", "First", [], "Why?")
            self.assertEqual(answer, "More")
            command = spawn.call_args.args
            self.assertEqual(command[command.index("--resume") + 1], self.SESSION)
            self.assertEqual(spawn.call_args.kwargs["cwd"], str(Path(directory) / self.CHAT))
            self.assertEqual(process.communicate.call_args.args[0].decode(), "Why?")

    async def test_follow_up_needs_a_valid_session_and_a_surviving_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            chat = ClaudeChat(directory)
            with self.assertRaises(ValueError):
                await chat.follow_up(self.CHAT, None, [], "", "A", [], "Why?")
            with self.assertRaises(RuntimeError):
                await chat.follow_up(self.CHAT, self.SESSION, [], "", "A", [], "Why?")
