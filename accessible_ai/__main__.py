import argparse
import asyncio
from dataclasses import dataclass, replace
import os
from pathlib import Path
import re
import socket
import ssl
from urllib.parse import urlsplit

from .accounts import AccountStore
from .claude import ClaudeChat, find_claude
from .google_auth import GoogleVerifier
from .logs import configure_logging
from .openai_api import OPENROUTER_KEY_VARIABLE, OpenAIAnswer
from .pipeline import CodexAnswer, DEFAULT_MODEL, DEFAULT_PROMPT, find_codex
from .providers import HOSTED_CHOICES, ProviderSelector
from .knowledge import KnowledgeBase
from .migrate import migrate_owner_data
from .page_check import AVAILABLE as PAGE_CHECK_AVAILABLE, check_page_png, live_outline
from .photos import PhotoStore
from .server import Application
from .state import ResponseState
from .workspace import Workspace
from .whatsapp import WhatsAppDelivery


TOKEN_MIN_LENGTH = 16
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]+")
ROOT = Path(__file__).resolve().parents[1]
USER_ID_PATTERN = re.compile(r"[0-9a-f]{12}")
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


@dataclass(frozen=True)
class DataPaths:
    photos: Path
    knowledge: Path
    recipients: Path
    accounts: Path
    users: Path
    whatsapp_auth: Path | None  # None keeps the WhatsApp skill's own session folder (the PC)


def data_paths(options):
    base = options.data_dir or ROOT / ".runtime"
    return DataPaths(
        photos=options.photo_dir or base / "photos",
        knowledge=options.knowledge_file or base / "knowledge.json",
        recipients=base / "whatsapp-recipients.json",
        accounts=base / "accounts.db",
        users=base / "users",
        whatsapp_auth=options.data_dir / "whatsapp-auth" if options.data_dir else None,
    )


def check_hosted(options):
    """Hosted mode runs on a server: OpenRouter only, no desktop, loopback only."""
    if not options.hosted:
        return
    if options.host not in LOOPBACK_HOSTS:
        raise ValueError("--hosted listens on a loopback address only (127.0.0.1, ::1 or localhost); "
                         "Nginx is the public entry.")
    if not options.demo and not os.environ.get(OPENROUTER_KEY_VARIABLE, "").strip():
        raise ValueError(f"--hosted needs {OPENROUTER_KEY_VARIABLE} in the environment.")
    if not options.public_url:
        raise ValueError("--hosted needs --public-url (cookie sign-in checks the page's origin).")
    if options.photo_dir or options.knowledge_file:
        raise ValueError("--photo-dir and --knowledge-file do not work with --hosted; "
                         "each person's data lives under --data-dir/users/<id>/.")
    options.no_desktop = True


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
    message = "--public-url must be an HTTPS origin (plain http only for 127.0.0.1, ::1 or localhost) with a valid hostname and port, without credentials, a path, a query, or a fragment"
    try:
        parsed = urlsplit(value)
        hostname, port = parsed.hostname, parsed.port
        invalid = (parsed.scheme != "https" and not (parsed.scheme == "http" and hostname in LOOPBACK_HOSTS)) or not hostname or any(character.isspace() for character in hostname) or "\\" in hostname or parsed.netloc.endswith(":") or port == 0 or parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment or parsed.path not in {"", "/"}
    except ValueError:
        raise ValueError(message) from None
    if invalid:
        raise ValueError(message)
    return value.rstrip("/")


GOOGLE_CLIENT_VARIABLE = "ACCESSIBLE_AI_GOOGLE_CLIENT_ID"
OWNER_EMAIL_VARIABLE = "ACCESSIBLE_AI_OWNER_EMAIL"


def google_login(environ=os.environ):
    """The owner's Google admin sign-in from the environment, or None when it is not set up.
    The owner email lives only in the server environment, never in the (public) code."""
    client_id = environ.get(GOOGLE_CLIENT_VARIABLE, "").strip()
    owner_email = environ.get(OWNER_EMAIL_VARIABLE, "").strip()
    if not client_id and not owner_email:
        return None
    if not client_id or not owner_email:
        raise ValueError(f"Set both {GOOGLE_CLIENT_VARIABLE} and {OWNER_EMAIL_VARIABLE} "
                         "for Google admin sign-in, or neither.")
    if "@" not in owner_email:
        raise ValueError(f"{OWNER_EMAIL_VARIABLE} must be an email address.")
    return GoogleVerifier(client_id, owner_email)


def build_app(options):
    paths = data_paths(options)
    accounts = None
    if options.hosted:
        # A corrupt accounts.db raises here and stops startup; never fall back to open access.
        migrate_owner_data(paths.accounts.parent)
        accounts = AccountStore(paths.accounts)
        owner_dir = paths.users / "owner"
        paths = replace(paths, photos=owner_dir / "photos", knowledge=owner_dir / "knowledge.json")
    provider = CodexAnswer(options.model, options.timeout, demo=options.demo)
    chat_provider = None
    if not options.hosted:
        try:
            if not options.demo:
                find_claude()
            chat_provider = ClaudeChat(paths.photos / "chats", timeout=options.timeout,
                                       demo=options.demo)
        except RuntimeError:
            chat_provider = None  # Without Claude Code, photos are answered one at a time by Codex.
    knowledge = KnowledgeBase(paths.knowledge)

    def missing(finder):
        try:
            finder()
        except RuntimeError as error:
            return str(error)
        return ""

    apis = {
        "openrouter": OpenAIAnswer.openrouter(
            options.openrouter_model or os.environ.get("OPENROUTER_MODEL"),
            options.timeout, demo=options.demo),
    }
    if options.hosted:
        selector = ProviderSelector(provider, None, apis, choices=HOSTED_CHOICES,
                                    default="openrouter")
    else:
        selector = ProviderSelector(
            provider, chat_provider, apis,
            availability=lambda: {} if options.demo else
            {name: reason for name, reason in (("codex", missing(find_codex)),) if reason})
    holder = []

    def workspace_factory(user_id):
        if not USER_ID_PATTERN.fullmatch(user_id):
            raise KeyError(user_id)
        folder = users_dir / user_id
        return Workspace(holder[0], user_id, ResponseState(), PhotoStore(folder / "photos"),
                         KnowledgeBase(folder / "knowledge.json"))

    users_dir = paths.users
    app = Application(ResponseState(), selector, prompt=options.prompt, token=options.token,
                       knowledge=knowledge,
                       whatsapp=None if options.demo else
                       WhatsAppDelivery(paths.recipients, auth_dir=paths.whatsapp_auth),
                       share_origin=options.public_url,
                       page_checker=check_page_png if PAGE_CHECK_AVAILABLE else None,
                       live_checker=live_outline if PAGE_CHECK_AVAILABLE else None,
                       photos=PhotoStore(paths.photos),
                       chat_provider=chat_provider, selector=selector,
                       accounts=accounts,
                       public_url=options.public_url if accounts is not None else None,
                       workspace_factory=workspace_factory if accounts is not None else None,
                       data_dir=options.data_dir if accounts is not None else None,
                       google=google_login() if accounts is not None else None)
    holder.append(app)  # the factory needs the Application, which is built after it
    return app


async def run(options):
    app = build_app(options)
    state = app.owner.state
    desktop = None
    context = None
    if options.cert:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(options.cert, options.key)
    if not options.demo and not options.hosted:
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
    if options.hosted:
        print(f"Accessible AI (hosted) is listening on {protocol}://{options.host}:{options.port}/",
              flush=True)
    else:
        print("Accessible AI is starting. Open this URL on your phone (same Wi-Fi):", flush=True)
        for address in sorted(addresses):
            print(f"  {protocol}://{address}:{options.port}/", flush=True)
    if options.public_url:
        print(f"Public URL: {options.public_url.rstrip('/')}/", flush=True)
    if options.hosted:
        print("Admin Google sign-in: " + ("on" if app.google else "off (owner token only)"),
              flush=True)
    if not options.hosted:
        print("Top-right: capture | Bottom-left: start/resume | Ctrl+V: paste remainder | Escape: pause | Ctrl+C here: quit", flush=True)
    if options.demo:
        print("DEMO: uses a fixed response without calling a model.", flush=True)
    try:
        await app.run(options.host, options.port, context)
    finally:
        if desktop:
            desktop.stop()


def build_parser():
    parser = argparse.ArgumentParser(description="Reviewed image responses with user-paced Windows typing")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--public-url", help="Public HTTPS address of a reverse proxy or Cloudflare Tunnel")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Codex model")
    parser.add_argument("--openrouter-model",
                        help="OpenRouter model (default: OPENROUTER_MODEL or qwen/qwen4-max)")
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("--dwell", type=float, default=0.45, help="Seconds to dwell in a corner")
    parser.add_argument("--prompt", default=DEFAULT_PROMPT)
    parser.add_argument("--prompt-file", type=Path, help="UTF-8 instructions for both input sources")
    parser.add_argument("--knowledge-file", type=Path, help="Local extracted-document store")
    parser.add_argument("--photo-dir", type=Path, help="Directory for captured photos")
    parser.add_argument("--no-desktop", action="store_true", help="Serve phone uploads without keyboard hooks or screenshots")
    parser.add_argument("--demo", action="store_true", help="Use a fixed answer without calling Codex")
    parser.add_argument("--cert", help="TLS certificate PEM file")
    parser.add_argument("--key", help="TLS private key PEM file")
    parser.add_argument("--hosted", action="store_true",
                        help="Run on a server: OpenRouter only, no desktop, loopback only")
    parser.add_argument("--data-dir", type=Path,
                        help="One folder for photos, chats, the knowledge base and WhatsApp data")
    return parser


def main():
    parser = build_parser()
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
    try:
        check_hosted(options)
    except ValueError as error:
        parser.error(str(error))
    configure_logging()
    try:
        asyncio.run(run(options))
    except KeyboardInterrupt:
        pass
    except (RuntimeError, OSError) as error:
        parser.exit(1, f"Error: {error}\n")


if __name__ == "__main__":
    main()
