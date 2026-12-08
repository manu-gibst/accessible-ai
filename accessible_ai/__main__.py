import argparse
import asyncio
import logging
import os
from pathlib import Path
import re
import socket
import ssl
from urllib.parse import urlsplit

from .claude import ClaudeChat, find_claude
from .openai_api import OPENAI_MODEL, OpenAIAnswer
from .pipeline import CodexAnswer, DEFAULT_MODEL, DEFAULT_PROMPT, find_codex
from .providers import ProviderSelector
from .knowledge import KnowledgeBase
from .page_check import AVAILABLE as PAGE_CHECK_AVAILABLE, check_page_png, live_outline
from .photos import PhotoStore
from .server import Application
from .state import ResponseState
from .whatsapp import WhatsAppDelivery


TOKEN_MIN_LENGTH = 16
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]+")


def validate_access_token(value):
    if not value:
        return ""
    if len(value) < TOKEN_MIN_LENGTH or not TOKEN_PATTERN.fullmatch(value):
        raise ValueError(
            "ACCESSIBLE_AI_TOKEN must be at least 16 URL-safe characters "
            "(A-Z, a-z, 0-9, -, _)."
        )
    return value


def access_token():
    return validate_access_token(os.environ.get("ACCESSIBLE_AI_TOKEN", ""))


def validate_public_url(value):
    message = "--public-url must be an HTTPS origin with a valid hostname and port, without credentials, a path, a query, or a fragment"
    try:
        parsed = urlsplit(value)
        hostname, port = parsed.hostname, parsed.port
        invalid = parsed.scheme != "https" or not hostname or any(character.isspace() for character in hostname) or "\\" in hostname or parsed.netloc.endswith(":") or port == 0 or parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment or parsed.path not in {"", "/"}
    except ValueError:
        raise ValueError(message) from None
    if invalid:
        raise ValueError(message)
    return value.rstrip("/")


async def run(options):
    state = ResponseState()
    provider = CodexAnswer(options.model, options.timeout, demo=options.demo)
    photo_directory = Path(options.photo_dir or
                           Path(__file__).resolve().parents[1] / ".runtime" / "photos")
    try:
        if not options.demo:
            find_claude()
        chat_provider = ClaudeChat(photo_directory / "chats", timeout=options.timeout, demo=options.demo)
    except RuntimeError:
        chat_provider = None  # Without Claude Code, photos are answered one at a time by Codex.
    knowledge = KnowledgeBase(options.knowledge_file or
                              Path(__file__).resolve().parents[1] / ".runtime" / "knowledge.json")
    def missing(finder):
        try:
            finder()
        except RuntimeError as error:
            return str(error)
        return ""

    apis = {
        "openai": OpenAIAnswer(options.openai_model or os.environ.get("OPENAI_MODEL"),
                               options.timeout, demo=options.demo),
        "openrouter": OpenAIAnswer.openrouter(
            options.openrouter_model or os.environ.get("OPENROUTER_MODEL"),
            options.timeout, demo=options.demo),
    }
    selector = ProviderSelector(
        provider, chat_provider, apis,
        availability=lambda: {} if options.demo else
        {name: reason for name, reason in (("codex", missing(find_codex)),) if reason})
    app = Application(state, selector, prompt=options.prompt, token=options.token,
                      knowledge=knowledge,
                      manual_camera_submit=options.manual_camera_submit,
                      whatsapp=None if options.demo else WhatsAppDelivery(),
                      share_origin=options.public_url,
                      page_checker=check_page_png if PAGE_CHECK_AVAILABLE else None,
                      live_checker=live_outline if PAGE_CHECK_AVAILABLE else None,
                      photos=PhotoStore(photo_directory),
                      chat_provider=chat_provider, selector=selector)
    desktop = None
    context = None
    if options.cert:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(options.cert, options.key)
    if not options.demo:
        try:
            find_codex()
        except RuntimeError:
            find_claude()  # Codex is optional while Claude Code can answer.
    if not options.no_desktop:
        from .desktop import Desktop
        loop = asyncio.get_running_loop()
        desktop = Desktop(state, lambda: loop.call_soon_threadsafe(app.submit), options.dwell)
        app.capture = desktop.capture
        desktop.start()
    protocol = "https" if context else "http"
    addresses = {"127.0.0.1"} if options.host in {"0.0.0.0", "::"} else {options.host}
    if options.host == "0.0.0.0":
        try:
            addresses.update(socket.gethostbyname_ex(socket.gethostname())[2])
        except OSError:
            pass
    print("Accessible AI is starting. Open this URL on your phone (same Wi-Fi):", flush=True)
    for address in sorted(addresses):
        print(f"  {protocol}://{address}:{options.port}/", flush=True)
    if options.public_url:
        print(f"Public URL: {options.public_url.rstrip('/')}/", flush=True)
    print("Top-right: capture | Bottom-left: start/resume | Ctrl+V: paste remainder | Escape: pause | Ctrl+C here: quit", flush=True)
    if options.demo:
        print("DEMO: uses a fixed response without calling Codex.", flush=True)
    try:
        await app.run(options.host, options.port, context)
    finally:
        if desktop:
            desktop.stop()


def main():
    parser = argparse.ArgumentParser(description="Reviewed image responses with user-paced Windows typing")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--public-url", help="Public HTTPS address of a reverse proxy or Cloudflare Tunnel")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Codex model")
    parser.add_argument("--openai-model", help="OpenAI API model (default: OPENAI_MODEL or the Codex model)")
    parser.add_argument("--openrouter-model",
                        help="OpenRouter model (default: OPENROUTER_MODEL or openai/gpt-6.1-sol)")
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("--dwell", type=float, default=0.45, help="Seconds to dwell in a corner")
    parser.add_argument("--prompt", default=DEFAULT_PROMPT)
    parser.add_argument("--prompt-file", type=Path, help="UTF-8 instructions for both input sources")
    parser.add_argument("--knowledge-file", type=Path, help="Local extracted-document store")
    parser.add_argument("--photo-dir", type=Path, help="Directory for captured wearable photos")
    parser.add_argument("--manual-camera-submit", action="store_true",
                        help="Stage wearable photos until the app page submits them")
    parser.add_argument("--no-desktop", action="store_true", help="Serve phone uploads without keyboard hooks or screenshots")
    parser.add_argument("--demo", action="store_true", help="Use a fixed answer without calling Codex")
    parser.add_argument("--cert", help="TLS certificate PEM file")
    parser.add_argument("--key", help="TLS private key PEM file")
    options = parser.parse_args()
    try:
        options.token = access_token()
    except ValueError as error:
        parser.error(str(error))
    if options.public_url:
        try:
            options.public_url = validate_public_url(options.public_url)
        except ValueError as error:
            parser.error(str(error))
    if bool(options.cert) != bool(options.key):
        parser.error("--cert and --key must be supplied together")
    if options.dwell <= 0 or options.timeout <= 0 or not 1 <= options.port <= 65535:
        parser.error("Dwell and timeout must be positive; port must be 1–65535")
    if options.prompt_file:
        options.prompt = options.prompt_file.read_text(encoding="utf-8")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")
    try:
        asyncio.run(run(options))
    except KeyboardInterrupt:
        pass
    except (RuntimeError, OSError) as error:
        parser.exit(1, f"Error: {error}\n")


if __name__ == "__main__":
    main()
