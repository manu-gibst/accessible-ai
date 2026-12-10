import asyncio
from contextlib import suppress
from http import HTTPStatus
from html import escape
import hmac
import logging
from pathlib import Path
import secrets
from urllib.parse import parse_qs, urlsplit

from websockets.asyncio.server import serve
from websockets.http11 import Response
from websockets.datastructures import Headers

from .pipeline import DEFAULT_PROMPT
from .images import MAX_IMAGE_BYTES, MAX_PIXELS, StagedPhoto, normalize_image, preview_jpeg  # noqa: F401 (re-exported)
from .knowledge import KnowledgeBase
from .workspace import BUSY, MAX_LIVE_CHECKS, PAGE_CHECK_TIMEOUT, Workspace  # noqa: F401 (re-exported)


MAX_AI_REQUESTS = 4
LOGGER = logging.getLogger(__name__)


class Application:
    def __init__(self, state, provider, capture=None, prompt=DEFAULT_PROMPT, token="",
                 knowledge=None, photos=None, whatsapp=None,
                 share_origin=None, page_checker=None, live_checker=None, chat_provider=None, selector=None,
                 accounts=None, workspace_factory=None, public_url=None):
        self.provider = provider
        self.chat_provider = chat_provider  # ClaudeChat: gallery chats become Claude Code sessions
        self.selector = selector  # ProviderSelector: the live AI provider choice, or None
        self.capture, self.prompt, self.token = capture, prompt, token
        self.connection_ids = {}  # websocket -> short id used only in the connection log
        self.whatsapp = whatsapp
        self.share_origin = share_origin.rstrip("/") if share_origin else None
        self.page_checker = page_checker  # bytes -> PageCheck, or None to disable the check
        self.live_checker = live_checker  # JPEG bytes -> 4 corner fractions or None (live outline)
        self.accounts = accounts  # AccountStore, or None in legacy single-user mode
        self.workspace_factory = workspace_factory  # user_id -> Workspace (hosted mode)
        self.public_url = public_url
        self.ai_running = 0  # global AI requests in flight
        self.live_running = 0  # global live page checks in flight
        self.owner = Workspace(self, "owner", state, photos,
                               knowledge if knowledge is not None else KnowledgeBase())
        self.workspaces = {"owner": self.owner}

    def workspace(self, user_id):
        """The person's workspace; created on first use through the factory."""
        found = self.workspaces.get(user_id)
        if found is None:
            if self.workspace_factory is None:
                raise KeyError(user_id)
            found = self.workspaces[user_id] = self.workspace_factory(user_id)
        return found

    def add_workspace_for_tests(self, user_id):
        """Test-only: register an empty workspace (fresh state, no photos, empty knowledge base)."""
        from .state import ResponseState
        found = self.workspaces[user_id] = Workspace(
            self, user_id, ResponseState(), None, KnowledgeBase())
        return found

    def reserve_ai_slot(self):
        if self.ai_running >= MAX_AI_REQUESTS:
            return False
        self.ai_running += 1
        return True

    def release_ai_slot(self):
        self.ai_running = max(0, self.ai_running - 1)

    def active_chat(self):
        """The chat backend for the current provider choice (None: photos answer one at a time)."""
        return self.selector.chat_provider() if self.selector is not None else self.chat_provider

    def submit(self, data=None, prompt=None, normalized=False):
        """Desktop trigger: start a request in the owner's workspace."""
        return self.owner.submit(data, prompt, normalized)

    async def connection(self, websocket):
        connection_id = secrets.token_hex(3)
        is_viewer = (parse_qs(urlsplit(websocket.request.path).query).get("preview") or []) == ["1"]
        workspace = self.owner  # Task 4: chosen from the handshake identity
        self.connection_ids[websocket] = connection_id
        try:
            await workspace.connection(websocket, connection_id, is_viewer)
        finally:
            self.connection_ids.pop(websocket, None)

    async def publish(self):
        while True:
            for workspace in list(self.workspaces.values()):
                await workspace.publish_if_changed()
            await asyncio.sleep(0.1)

    def is_authorized(self, request):
        if not self.token:
            return True
        header = request.headers.get("Authorization", "")
        provided = header[7:].strip() if header.startswith("Bearer ") else ""
        if not provided:
            query = parse_qs(urlsplit(request.path).query)
            provided = (query.get("token") or [""])[0]
        return hmac.compare_digest(provided, self.token)

    def http_request(self, connection, request):
        path = urlsplit(request.path).path
        if path == "/ws" and request.headers.get("Upgrade", "").lower() == "websocket":
            if not self.is_authorized(request):
                return connection.respond(HTTPStatus.UNAUTHORIZED, "Unauthorized\n")
            return None
        if path.startswith("/share/"):
            photos = self.owner.photos  # Task 4: search every workspace
            if photos is None:
                return connection.respond(HTTPStatus.NOT_FOUND, "Not found\n")
            parts = path.strip("/").split("/")
            if len(parts) not in {2, 3} or (len(parts) == 3 and parts[2] != "image"):
                return connection.respond(HTTPStatus.NOT_FOUND, "Not found\n")
            try:
                item = photos.shared(parts[1])
                if len(parts) == 3:
                    body = photos.shared_image(parts[1])
                    content_type = "image/jpeg"
                else:
                    answer = escape(item["answer"])
                    token = parts[1]
                    body = ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
                            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
                            "<meta name=\"robots\" content=\"noindex,nofollow\">"
                            "<title>Photo and answer</title>"
                            "<link rel=\"stylesheet\" href=\"/vendor/katex.min.css\"><style>"
                            "body{font-family:system-ui,sans-serif;background:#f7f7f7;color:#171717;"
                            "max-width:850px;margin:0 auto;padding:20px}img{display:block;max-width:100%;"
                            "height:auto;border-radius:12px}article{white-space:pre-wrap;overflow-wrap:anywhere;"
                            "line-height:1.6;background:white;padding:20px;border-radius:12px;margin-top:20px}"
                            "article[data-rendered]{white-space:normal}article .katex-display{overflow-x:auto}"
                            "</style></head><body><main><h1>Photo and answer</h1>"
                            f"<img src=\"/share/{token}/image\" alt=\"Shared photo\">"
                            f"<article id=\"answer\">{answer}</article></main>"
                            "<script src=\"/vendor/answer-renderer.js\" defer></script>"
                            "<script src=\"/vendor/share-page.js\" defer></script>"
                            "</body></html>").encode("utf-8")
                    content_type = "text/html; charset=utf-8"
            except (ValueError, OSError):
                return connection.respond(HTTPStatus.NOT_FOUND, "Not found\n")
            return Response(200, "OK", Headers({
                "Content-Type": content_type, "Content-Length": str(len(body)),
                "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff", "X-Robots-Tag": "noindex, nofollow",
                "Content-Security-Policy": "default-src 'none'; img-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; base-uri 'none'; frame-ancestors 'none'",
            }), body)
        web_root = Path(__file__).parent / "web"
        if path in {"/", "/index.html"}:
            file = web_root / "index.html"
            content_type = "text/html; charset=utf-8"
        elif path in {"/classic", "/classic.html"}:
            # The original single-file page, kept as a fallback to the ClearLens UI.
            file = web_root / "classic.html"
            content_type = "text/html; charset=utf-8"
        elif path == "/phone-camera.html":
            file = web_root / "phone-camera.html"
            content_type = "text/html; charset=utf-8"
        elif path.startswith("/_next/"):
            # Static files built from web-ui/ (see web-ui/package.json).
            file = (web_root / path.lstrip("/")).resolve()
            if not file.is_relative_to((web_root / "_next").resolve()) or not file.is_file():
                return connection.respond(HTTPStatus.NOT_FOUND, "Not found\n")
            content_type = {
                ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
                ".woff2": "font/woff2", ".woff": "font/woff",
            }.get(file.suffix)
            if content_type is None:
                return connection.respond(HTTPStatus.NOT_FOUND, "Not found\n")
        elif path.startswith("/vendor/"):
            file = (web_root / path.lstrip("/")).resolve()
            if not file.is_relative_to((web_root / "vendor").resolve()) or not file.is_file():
                return connection.respond(HTTPStatus.NOT_FOUND, "Not found\n")
            content_type = {
                ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
                ".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf",
            }.get(file.suffix)
            if content_type is None:
                return connection.respond(HTTPStatus.NOT_FOUND, "Not found\n")
        else:
            return connection.respond(HTTPStatus.NOT_FOUND, "Not found\n")
        body = file.read_bytes()
        return Response(200, "OK", Headers({
            "Content-Type": content_type, "Content-Length": str(len(body)),
            "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'",
        }), body)


    async def run(self, host, port, ssl=None):
        publisher = asyncio.create_task(self.publish())
        try:
            async with serve(self.connection, host, port, process_request=self.http_request,
                             max_size=14 * 1024 * 1024, max_queue=2, compression=None,
                             ssl=ssl, open_timeout=10, close_timeout=3):
                await asyncio.Future()
        finally:
            publisher.cancel()
            with suppress(asyncio.CancelledError):
                await publisher
            for workspace in list(self.workspaces.values()):
                await workspace.close()
