import asyncio
from contextlib import suppress
from dataclasses import dataclass
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
import json
from html import escape
import hmac
import logging
from pathlib import Path
import re
import secrets
import shutil
from urllib.parse import parse_qs, urlsplit

from websockets.asyncio.server import serve
from websockets.http11 import Response
from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosed

from .accounts import ADMIN_SESSION_TTL, OWNER_ID, AccountError
from .google_auth import GoogleLoginError
from .pipeline import DEFAULT_PROMPT
from .images import MAX_IMAGE_BYTES, MAX_PIXELS, StagedPhoto, normalize_image, preview_jpeg  # noqa: F401 (re-exported)
from .knowledge import KnowledgeBase
from .workspace import BUSY, MAX_LIVE_CHECKS, PAGE_CHECK_TIMEOUT, Workspace  # noqa: F401 (re-exported)


MAX_AI_REQUESTS = 4
COOKIE = "__Host-aai"
PAGE_CSP = "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'"
ADMIN_CSP = ("default-src 'self'; "
             "script-src 'self' 'unsafe-inline' https://accounts.google.com/gsi/client; style-src 'self' 'unsafe-inline' https://accounts.google.com/gsi/style; frame-src https://accounts.google.com/gsi/; connect-src 'self' https://accounts.google.com/gsi/; img-src 'self' data: https://*.googleusercontent.com; base-uri 'none'; frame-ancestors 'none'")
ADMIN_COOKIE = "__Host-aai-admin"  # the owner's admin session after a Google sign-in
COOKIE_MAX_AGE = 15552000
USER_ID_PATTERN = re.compile(r"[0-9a-f]{12}")
LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class Identity:
    user_id: str
    device_id: str | None  # None for the master token and personal links
    role: str  # "viewer" | "camera" | "any" (master token) | "admin"
    admin: bool = False
    link: bool = False  # signed in with the person's personal link
    email: str | None = None  # the owner's Google email for an admin session
    session: str | None = None  # the admin session secret, so Sign out can end it

    @property
    def socket_key(self):
        """Key in Application.device_sockets, so removing access can close live sockets."""
        return link_socket_key(self.user_id) if self.link else self.device_id


def link_socket_key(user_id):
    return f"link:{user_id}"  # device ids are hex, so this never collides


def cookie_value(header, name):
    """One cookie's value from a Cookie header, or "" when absent or malformed."""
    try:
        jar = SimpleCookie()
        jar.load(header)
        morsel = jar.get(name)
        return morsel.value if morsel is not None else ""
    except (CookieError, ValueError):
        return ""


def folder_stats(path):
    """(photo count, total bytes) of one person's folder. Thumbnails are not counted as photos."""
    count = total = 0
    try:
        for file in Path(path).rglob("*"):
            try:
                if not file.is_file():
                    continue
                total += file.stat().st_size
            except OSError:
                continue
            if file.name.endswith(".jpg") and not file.name.endswith(".thumb.jpg"):
                count += 1
    except OSError:
        pass
    return count, total


class Application:
    def __init__(self, state, provider, capture=None, prompt=DEFAULT_PROMPT, token="",
                 knowledge=None, photos=None, whatsapp=None,
                 share_origin=None, page_checker=None, live_checker=None, chat_provider=None, selector=None,
                 accounts=None, workspace_factory=None, public_url=None, data_dir=None,
                 google=None):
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
        self.google = google  # GoogleVerifier for the owner's admin sign-in, or None
        self.workspace_factory = workspace_factory  # user_id -> Workspace (hosted mode)
        self.public_url = public_url
        parts = urlsplit(public_url) if public_url else None
        self.public_origin = f"{parts.scheme}://{parts.netloc}" if parts and parts.netloc else ""
        self.data_dir = Path(data_dir) if data_dir else None  # holds users/<id>/ (hosted mode)
        self.device_sockets = {}  # device id -> live sockets, closed when access is removed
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
        join = getattr(websocket, "aai_join", None)
        if join is not None:
            await websocket.send(json.dumps({"type": "joined", "role": join[1].role}))
            await websocket.close(1000)
            return
        if getattr(websocket, "aai_admin_config", False):
            # Public settings the admin page needs before anyone signs in.
            await websocket.send(json.dumps({
                "type": "admin_config",
                "google_client_id": self.google.client_id if self.google else "",
            }))
            await websocket.close(1000)
            return
        identity = getattr(websocket, "aai_identity", None)
        if identity is None:  # connection() served without http_request (some tests)
            identity = Identity(OWNER_ID, None, "any")
        if identity.admin:
            await self.admin_connection(websocket, identity)
            return
        is_viewer = (parse_qs(urlsplit(websocket.request.path).query).get("preview") or []) == ["1"]
        try:
            workspace = self.workspace(identity.user_id)
        except KeyError:
            await websocket.close(1008, "Access was removed.")
            return
        self.connection_ids[websocket] = connection_id
        socket_key = identity.socket_key
        if socket_key is not None:
            self.device_sockets.setdefault(socket_key, set()).add(websocket)
        try:
            await workspace.connection(websocket, connection_id, is_viewer)
        finally:
            self.connection_ids.pop(websocket, None)
            if socket_key is not None:
                sockets = self.device_sockets.get(socket_key)
                if sockets is not None:
                    sockets.discard(websocket)
                    if not sockets:
                        self.device_sockets.pop(socket_key, None)

    async def close_device(self, device_id):
        for socket in list(self.device_sockets.get(device_id, ())):
            with suppress(Exception):
                await socket.close(1008, "Access was removed.")

    def new_pairing(self, user_id):
        """A one-time code that makes a camera phone for this person."""
        if self.accounts is None:
            raise ValueError("Pairing needs the hosted server.")
        return self.accounts.new_pairing(user_id)  # AccountError is a ValueError

    def record_answer(self, user_id):
        """Count one finished request. Logs the id only, never content."""
        LOGGER.info("answer user=%s", user_id)
        if self.accounts is not None:
            try:
                self.accounts.record_answer(user_id)
            except Exception:
                LOGGER.warning("Could not record usage")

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

    def identify(self, request):
        """The caller's Identity, or an HTTPStatus for the error response."""
        query = parse_qs(urlsplit(request.path).query)
        if self.accounts is None:  # legacy single-user mode
            return Identity(OWNER_ID, None, "any") if self.is_authorized(request) \
                else HTTPStatus.UNAUTHORIZED
        wants_admin = (query.get("admin") or [""])[0] == "1"
        if self.token and self.is_authorized(request):  # master token
            if wants_admin:
                return Identity(OWNER_ID, None, "admin", admin=True)
            return Identity(OWNER_ID, None, "any")
        is_viewer = (query.get("preview") or [""])[0] == "1"
        if wants_admin:  # the owner's Google session cookie
            session = cookie_value(request.headers.get("Cookie", ""), ADMIN_COOKIE)
            email = self.accounts.admin_session(session) if session else None
            if email is None:
                return HTTPStatus.UNAUTHORIZED
            if not self.public_origin or request.headers.get("Origin", "") != self.public_origin:
                return HTTPStatus.FORBIDDEN
            return Identity(OWNER_ID, None, "admin", admin=True, email=email, session=session)
        link = (query.get("key") or [""])[0]
        if link:  # the personal link is the credential: no cookie or Origin needed
            user_id = self.accounts.link_user(link)
            if user_id is None:
                return HTTPStatus.UNAUTHORIZED
            if wants_admin or not is_viewer:
                return HTTPStatus.FORBIDDEN
            return Identity(user_id, None, "viewer", link=True)
        secret = cookie_value(request.headers.get("Cookie", ""), COOKIE)
        device = self.accounts.authenticate(secret) if secret else None
        if device is None:
            return HTTPStatus.UNAUTHORIZED
        origin = request.headers.get("Origin", "")
        if not self.public_origin or origin != self.public_origin:
            return HTTPStatus.FORBIDDEN
        if wants_admin or (device.role == "viewer") != is_viewer:
            return HTTPStatus.FORBIDDEN
        return Identity(device.user_id, device.id, device.role)

    def http_response(self, connection, request, response):
        join = getattr(connection, "aai_join", None)
        if join is not None and response.status_code == 101:
            response.headers["Set-Cookie"] = (
                f"{COOKIE}={join[0]}; Max-Age={COOKIE_MAX_AGE}; Path=/; Secure; HttpOnly; SameSite=Strict")
        identity = getattr(connection, "aai_identity", None)
        if (getattr(connection, "aai_new_admin_session", False) and identity is not None
                and response.status_code == 101):
            response.headers["Set-Cookie"] = (
                f"{ADMIN_COOKIE}={identity.session}; Max-Age={ADMIN_SESSION_TTL}; Path=/; "
                "Secure; HttpOnly; SameSite=Strict")

    async def google_sign_in(self, connection, request, credential):
        """Admin handshake carrying a Google ID token: the owner gets an admin session."""
        if self.accounts is None or self.google is None:
            return connection.respond(HTTPStatus.NOT_FOUND, "Google sign-in is not set up.\n")
        if not self.public_origin or request.headers.get("Origin", "") != self.public_origin:
            return connection.respond(HTTPStatus.FORBIDDEN, "Forbidden\n")
        try:
            email = await asyncio.to_thread(self.google.owner, credential)
        except GoogleLoginError:
            LOGGER.info("admin Google sign-in refused")
            return connection.respond(HTTPStatus.UNAUTHORIZED, "Unauthorized\n")
        session = await asyncio.to_thread(self.accounts.new_admin_session, email)
        connection.aai_identity = Identity(OWNER_ID, None, "admin", admin=True,
                                           email=email, session=session)
        connection.aai_new_admin_session = True
        LOGGER.info("admin Google sign-in accepted")
        return None

    def find_share(self, token):
        """The PhotoStore that owns this share token, or None. The token is the credential."""
        user_ids = [OWNER_ID] if self.accounts is None else self.accounts.user_ids()
        for user_id in user_ids:
            try:
                workspace = self.workspace(user_id)
            except KeyError:
                continue
            if workspace.photos is None:
                continue
            try:
                workspace.photos.shared(token)
                return workspace.photos
            except ValueError:
                continue
        return None

    def workspace_dir(self, user_id):
        if self.data_dir is None or not USER_ID_PATTERN.fullmatch(user_id):
            return None
        return self.data_dir / "users" / user_id

    async def send_admin_users(self, websocket):
        users = self.accounts.list_users()
        for user in users:
            folder = self.data_dir / "users" / user["id"] if self.data_dir else None
            user["photos"], user["bytes"] = await asyncio.to_thread(folder_stats, folder) \
                if folder else (0, 0)
            # The link is in the list so the page can copy it at once (Safari only allows a
            # clipboard write right in the click, not after a server round trip).
            user["link"] = None if user["revoked"] else \
                f"/?key={self.accounts.personal_link(user['id'])}"
        await websocket.send(json.dumps({"type": "admin_users", "users": users}))

    async def admin_connection(self, websocket, identity=None):
        LOGGER.info("admin connection opened")
        try:
            await websocket.send(json.dumps({
                "type": "admin_hello", "email": identity.email if identity else None}))
            async for raw in websocket:
                try:
                    message = json.loads(raw)
                    if not isinstance(message, dict):
                        raise ValueError("Expected an admin message.")
                    if message.get("type") == "admin_sign_out":
                        if identity is not None and identity.session:
                            await asyncio.to_thread(self.accounts.end_admin_session,
                                                    identity.session)
                        await websocket.close(1000, "Signed out.")
                        return
                    await self.admin_message(websocket, message)
                except (ValueError, TypeError) as error:  # AccountError is a ValueError
                    await websocket.send(json.dumps({"type": "error", "message": str(error)}))
        except ConnectionClosed:
            pass
        finally:
            LOGGER.info("admin connection closed")

    async def admin_message(self, websocket, message):
        kind = message.get("type")
        user_id = message.get("user_id")
        if kind == "admin_list":
            pass
        elif kind == "admin_create_user":
            person = await asyncio.to_thread(self.accounts.create_user, message.get("name"))
            await self.send_invite(websocket, person["id"], person["name"])
        elif kind == "admin_new_invite":
            if not isinstance(user_id, str):
                raise ValueError("Choose a person.")
            known = {user["id"]: user["name"] for user in self.accounts.list_users()}
            if user_id not in known:
                raise ValueError("That person does not exist.")
            await self.send_invite(websocket, user_id, known[user_id])
            await self.close_device(link_socket_key(user_id))  # the old link stopped working
        elif kind == "admin_revoke_device":
            device_id = message.get("device_id")
            if not isinstance(device_id, str) or not self.accounts.revoke_device(device_id):
                raise ValueError("That phone does not exist or was already removed.")
            await self.close_device(device_id)
        elif kind == "admin_revoke_user":
            if not isinstance(user_id, str):
                raise ValueError("Choose a person.")
            device_ids = self.accounts.device_ids(user_id)
            self.accounts.revoke_user(user_id)
            for device_id in [*device_ids, link_socket_key(user_id)]:
                await self.close_device(device_id)
        elif kind == "admin_delete_user":
            if not isinstance(user_id, str):
                raise ValueError("Choose a person.")
            device_ids = self.accounts.device_ids(user_id)
            self.accounts.delete_user(user_id)
            for device_id in [*device_ids, link_socket_key(user_id)]:
                await self.close_device(device_id)
            workspace = self.workspaces.pop(user_id, None)
            if workspace is not None:
                await workspace.close()
            folder = self.workspace_dir(user_id)
            if folder is not None:
                await asyncio.to_thread(shutil.rmtree, folder, True)
        else:
            raise ValueError("Unknown admin message.")
        await self.send_admin_users(websocket)

    async def send_invite(self, websocket, user_id, name):
        code = self.accounts.new_invite(user_id)
        await websocket.send(json.dumps({
            "type": "admin_invite", "user_id": user_id, "name": name,
            "path": f"/?key={code}",
        }))

    async def http_request(self, connection, request):
        path = urlsplit(request.path).path
        if path == "/ws" and request.headers.get("Upgrade", "").lower() == "websocket":
            query = parse_qs(urlsplit(request.path).query)
            if (query.get("admin") or [""])[0] == "1":
                if (query.get("config") or [""])[0] == "1":
                    connection.aai_admin_config = True
                    return None
                credential = (query.get("google") or [""])[0]
                if credential:
                    return await self.google_sign_in(connection, request, credential)
            code = (query.get("join") or [""])[0]
            if code and self.accounts is not None:
                try:
                    connection.aai_join = self.accounts.redeem(code)
                except AccountError:
                    return connection.respond(
                        HTTPStatus.GONE, "This link no longer works.\n")
                return None
            identity = self.identify(request)
            if isinstance(identity, HTTPStatus):
                return connection.respond(
                    identity, "Unauthorized\n" if identity == HTTPStatus.UNAUTHORIZED else "Forbidden\n")
            connection.aai_identity = identity
            return None
        if path.startswith("/share/"):
            parts = path.strip("/").split("/")
            if len(parts) not in {2, 3} or (len(parts) == 3 and parts[2] != "image"):
                return connection.respond(HTTPStatus.NOT_FOUND, "Not found\n")
            photos = self.find_share(parts[1])
            if photos is None:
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
        elif path == "/admin":
            file = web_root / "admin.html"
            content_type = "text/html; charset=utf-8"
        elif re.fullmatch(r"/(join|pair)/[^/]+", path):
            # Only shows a button: opening the page never uses the code up.
            file = web_root / "join.html"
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
        admin = file.name == "admin.html"
        return Response(200, "OK", Headers({
            "Content-Type": content_type, "Content-Length": str(len(body)),
            "Cache-Control": "no-store",
            # Google sign-in on /admin needs the page origin as referrer, and its own frames.
            "Referrer-Policy": "strict-origin" if admin else "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": ADMIN_CSP if admin else PAGE_CSP,
        }), body)


    async def run(self, host, port, ssl=None):
        publisher = asyncio.create_task(self.publish())
        try:
            async with serve(self.connection, host, port, process_request=self.http_request,
                             process_response=self.http_response,
                             max_size=14 * 1024 * 1024, max_queue=2, compression=None,
                             ssl=ssl, open_timeout=10, close_timeout=3):
                await asyncio.Future()
        finally:
            publisher.cancel()
            with suppress(asyncio.CancelledError):
                await publisher
            for workspace in list(self.workspaces.values()):
                await workspace.close()
