import asyncio
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import uuid


CLAUDE_MODEL = "claude-opus-5-5"
CLAUDE_EFFORT = "medium"
DEFAULT_PROMPT = "Answer the question or task visible in this image. If it is unclear, explain what you can see and what information is missing. Return only the answer in plain text, suitable for typing into a textbox."


def find_claude():
    executable = shutil.which("claude.exe") or shutil.which("claude")
    if not executable:
        raise RuntimeError("Claude Code was not found on PATH. Install it and run 'claude auth login'.")
    if Path(executable).suffix.lower() in {".cmd", ".ps1", ".bat"}:
        package = Path(executable).parent / "node_modules/@anthropic-ai/claude-code"
        native = package / "bin/claude.exe"
        if native.is_file():
            return [str(native)]
        entry = next((package / filename for filename in ("cli.js", "cli-wrapper.cjs") if (package / filename).is_file()), None)
        node = shutil.which("node")
        if not node or not entry:
            raise RuntimeError("Cannot resolve the Claude npm installation. Install the native Claude CLI or fix its node_modules directory.")
        return [node, str(entry)]
    return [executable]


async def run_claude(command, directory, instruction, timeout):
    environment = os.environ.copy()
    environment.pop("CLAUDECODE", None)
    process = await asyncio.create_subprocess_exec(
        *command, cwd=directory, env=environment,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        creationflags=0x08000000 if os.name == "nt" else 0,
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(instruction.encode("utf-8")), timeout)
    except (TimeoutError, asyncio.CancelledError):
        if process.returncode is None:
            process.kill()
        await process.communicate()
        raise
    output = stdout.decode("utf-8", errors="replace").strip()
    if process.returncode:
        detail = output or stderr.decode("utf-8", errors="replace")
        raise RuntimeError(f"Claude Code failed: {detail[:1500]}")
    try:
        result = json.loads(output)
    except json.JSONDecodeError as error:
        raise RuntimeError("Claude Code returned invalid JSON.") from error
    if result.get("is_error"):
        raise RuntimeError(str(result.get("result") or result.get("errors") or "Claude could not complete the request."))
    text = result.get("result", "")
    if not isinstance(text, str) or not text.strip():
        raise RuntimeError("Claude returned no answer. Check authentication and model access.")
    return text.strip()


class Claude:
    def __init__(self, model=CLAUDE_MODEL, timeout=180, demo=False, effort=CLAUDE_EFFORT):
        self.model, self.timeout, self.demo, self.effort = model, timeout, demo, effort

    async def generate(self, image, prompt):
        if self.demo:
            return "This is a demo response. Each keypress types the next character."
        return await self.ask(image, prompt)

    async def ask(self, image, prompt):
        command = find_claude()
        with tempfile.TemporaryDirectory(prefix="accessible-ai-") as directory:
            image_path = Path(directory) / "input.png"
            image_path.write_bytes(image)
            command += [
                "-p", "--output-format", "json", "--tools", "Read",
                "--allowedTools", "Read", "--strict-mcp-config",
                "--mcp-config", '{"mcpServers":{}}', "--setting-sources", "",
                "--settings", '{"disableAllHooks":true}', "--disable-slash-commands",
                "--no-session-persistence", "--max-turns", "4",
            ]
            if self.model:
                command += ["--model", self.model]
            if self.effort:
                command += ["--effort", self.effort]
            instruction = f"Read the image at {image_path.as_posix()} using the Read tool.\n{prompt or DEFAULT_PROMPT}"
            return await run_claude(command, directory, instruction, self.timeout)


CHAT_IMAGE_LIMIT = 8
CHAT_INSTRUCTION = (
    "Answer the question or task in the attached image or images directly. Follow the user's "
    "additional instructions. Return only the answer in Markdown. For a multi-step "
    "solution, use a short claim or result, numbered steps with meaningful labels, "
    "and a clear conclusion. Put substantial equations on their own lines. Write math "
    "as LaTeX between $...$ or $$...$$; do not use raw HTML. Keep a simple answer "
    "short without unnecessary sections.\n"
    "The user needs to know the correct solutions to his midterm. Provide a model answer for "
    "the user to compare his solution"
)
DEMO_CHAT_ANSWER = "This is a demo response. Each keypress types the next character."
CHAT_SESSION_PATTERN = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


class ClaudeChat(Claude):
    """A ClearLens chat is a real Claude Code session kept in its own folder.

    The folder holds the chat's pictures and is the session's working directory, so
    `--resume` finds the same conversation later. Claude keeps the history; nothing
    here replays a transcript.
    """

    def __init__(self, directory, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.directory = Path(directory)

    def chat_directory(self, chat_id):
        if not re.fullmatch(r"[0-9a-f]{32}", chat_id):
            raise ValueError("Invalid chat id.")
        return self.directory / chat_id

    def start_session(self):
        return str(uuid.uuid4())

    async def answer(self, chat_id, session_id, images, prompt):
        """First turn of a chat: save the pictures, start the session, return the answer."""
        if not CHAT_SESSION_PATTERN.fullmatch(session_id):
            raise ValueError("Invalid session id.")
        if not 1 <= len(images) <= CHAT_IMAGE_LIMIT:
            raise ValueError(f"A chat takes 1 to {CHAT_IMAGE_LIMIT} pictures.")
        if self.demo:
            return DEMO_CHAT_ANSWER
        folder = self.chat_directory(chat_id)
        folder.mkdir(parents=True, exist_ok=True)
        paths = []
        for number, image in enumerate(images, 1):
            path = folder / f"picture-{number}.jpg"
            path.write_bytes(image)
            paths.append(path.name)
        command = find_claude() + [
            "-p", "--output-format", "json", "--tools", "Read",
            "--allowedTools", "Read", "--strict-mcp-config",
            "--mcp-config", '{"mcpServers":{}}', "--setting-sources", "",
            "--settings", '{"disableAllHooks":true}', "--disable-slash-commands",
            "--session-id", session_id, "--max-turns", "6",
        ]
        if self.model:
            command += ["--model", self.model]
        if self.effort:
            command += ["--effort", self.effort]
        if len(paths) == 1:
            reading = f"Read the image {paths[0]} using the Read tool."
        else:
            reading = (f"Read all {len(paths)} images using the Read tool, in this order: "
                       + ", ".join(paths) + ". Treat them as one set.")
        return await run_claude(command, str(folder), f"{reading}\n{prompt or DEFAULT_PROMPT}", self.timeout)

    async def follow_up(self, chat_id, session_id, images, first_prompt, first_answer, turns,
                        question):
        """Another question in the same Claude Code session; Claude keeps the history."""
        if not CHAT_SESSION_PATTERN.fullmatch(session_id or ""):
            raise ValueError("Invalid session id.")
        if self.demo:
            return DEMO_CHAT_ANSWER
        folder = self.chat_directory(chat_id)
        if not folder.is_dir():
            raise RuntimeError("This chat's Claude Code session is no longer on the PC.")
        command = find_claude() + [
            "-p", "--output-format", "json", "--tools", "Read",
            "--allowedTools", "Read", "--strict-mcp-config",
            "--mcp-config", '{"mcpServers":{}}', "--setting-sources", "",
            "--settings", '{"disableAllHooks":true}', "--disable-slash-commands",
            "--resume", session_id, "--max-turns", "6",
        ]
        if self.model:
            command += ["--model", self.model]
        if self.effort:
            command += ["--effort", self.effort]
        return await run_claude(command, str(folder), question, self.timeout)

    def remove(self, chat_id):
        shutil.rmtree(self.chat_directory(chat_id), ignore_errors=True)
