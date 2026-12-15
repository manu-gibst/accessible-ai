import asyncio
import base64
import binascii
from contextlib import suppress
from dataclasses import asdict, dataclass
from http import HTTPStatus
from html import escape
import hmac
from io import BytesIO
import json
import logging
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
import warnings

from PIL import Image, UnidentifiedImageError
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Response
from websockets.datastructures import Headers

from .pipeline import DEFAULT_PROMPT
from .claude import CHAT_IMAGE_LIMIT, CHAT_INSTRUCTION
from .photos import MAX_CHAT_PHOTOS
from .answer_text import typing_text
from .knowledge import KnowledgeBase, KnowledgeUpload, knowledge_context


MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 25_000_000
PAGE_CHECK_TIMEOUT = 5.0
LOGGER = logging.getLogger(__name__)


def normalize_image(data):
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("Image exceeds 10 MB. Choose a smaller photo.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data)) as source:
                if source.width * source.height > MAX_PIXELS:
                    raise ValueError("Image exceeds 25 megapixels. Choose a smaller photo.")
                from PIL import ImageOps
                image = ImageOps.exif_transpose(source).convert("RGB")
                image.thumbnail((2048, 2048))
                output = BytesIO()
                image.save(output, format="PNG")
                return output.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        raise ValueError("Unsupported or damaged image. Use JPEG, PNG, or WebP.") from error


def preview_jpeg(normalized_image):
    """Make a small, metadata-free preview from an already normalized image."""
    with Image.open(BytesIO(normalized_image)) as image:
        image.thumbnail((2048, 2048))
        output = BytesIO()
        image.save(output, format="JPEG", quality=82)
        return output.getvalue()


@dataclass
class StagedPhoto:
    capture_id: int
    image: bytes
    thumbnail: bytes
    owner: object
    page: dict | None = None


class Application:
    def __init__(self, state, provider, capture=None, prompt=DEFAULT_PROMPT, token="",
                 knowledge=None, manual_camera_submit=False, photos=None, whatsapp=None,
                 share_origin=None, page_checker=None, live_checker=None, chat_provider=None, selector=None,
                 describer=None):
        self.state, self.provider = state, provider
        self.describer = describer  # OpenAIAnswer (OpenRouter) that reads lecture slides, or None
        self.knowledge_job = None  # uploads with slide decks are described in the background
        self.chat_provider = chat_provider  # ClaudeChat: gallery chats become Claude Code sessions
        self.selector = selector  # ProviderSelector: the live AI provider choice, or None
        self.capture, self.prompt, self.token = capture, prompt, token
        self.clients = set()
        self.preview_clients = set()
        self.stream_clients = set()
        self.phone_stream_clients = set()
        self.camera_clients = set()
        self.phone_clients = set()
        self.photos = photos
        self.whatsapp = whatsapp
        self.share_origin = share_origin.rstrip("/") if share_origin else None
        self.whatsapp_tasks = set()
        self.job = None
        self.last_snapshot = None
        self.knowledge = knowledge if knowledge is not None else KnowledgeBase()
        self.manual_camera_submit = manual_camera_submit
        self.staged_photo = None  # StagedPhoto; never persisted.
        self.active_camera_request = None  # (request_id, owner); may coexist with a staged photo.
        self.capture_id = 0
        self.page_checker = page_checker  # bytes -> PageCheck, or None to disable the check
        self.page_check_tasks = set()
        self.live_checker = live_checker  # JPEG bytes -> 4 corner fractions or None (live outline)
        self.live_busy = set()  # live-check keys with a check running; extra frames are dropped

    def active_chat(self):
        """The chat backend for the current provider choice (None: photos answer one at a time)."""
        return self.selector.chat_provider() if self.selector is not None else self.chat_provider

    def submit(self, data=None, prompt=None, normalized=False):
        if not self.state.begin():
            return False
        self.job = asyncio.create_task(self.generate(data, prompt or self.prompt,
                                                     self.knowledge.snapshot, normalized))
        return True

    def schedule_whatsapp(self, answer, image):
        if self.whatsapp is None or not self.token or not self.whatsapp.numbers:
            return
        recipients = tuple(self.whatsapp.numbers)
        task = asyncio.create_task(self.deliver_whatsapp(answer, image, recipients))
        self.whatsapp_tasks.add(task)
        task.add_done_callback(self.whatsapp_tasks.discard)

    async def deliver_whatsapp(self, answer, image, recipients):
        try:
            photo = await asyncio.to_thread(preview_jpeg, image)
        except Exception:
            for number in recipients:
                await self.broadcast_preview_message({
                    "type": "whatsapp_delivery", "number": number, "state": "failed",
                    "message": "Could not prepare the photo for WhatsApp.",
                })
            return
        await self.whatsapp.deliver(answer, self.broadcast_preview_message, recipients, photo)

    async def generate(self, data, prompt, knowledge, normalized=False, notify_whatsapp=False,
                       answer_fn=None):
        try:
            await self.publish_now()
            if data is None:
                if self.capture is None:
                    raise ValueError("Desktop capture is disabled.")
                data = await asyncio.to_thread(self.capture)
            image = data if normalized else await asyncio.to_thread(normalize_image, data)
            if not normalized:
                await self.publish_preview(image)
            if answer_fn is not None:
                answer = await answer_fn(prompt, knowledge)
            elif not knowledge.empty:
                answer = await self.provider.generate(image, prompt, knowledge)
            else:
                answer = await self.provider.generate(image, prompt)
            self.state.ready(typing_text(answer), formatted=answer)
            if notify_whatsapp:
                self.schedule_whatsapp(answer, image)
        except TimeoutError:
            self.state.fail("AI request timed out. Try again or increase --timeout.")
        except asyncio.CancelledError:
            raise
        except Exception as error:
            LOGGER.warning("Image request failed: %s", error)
            self.state.fail(str(error))

    async def generate_gallery(self, photo_id, image, prompt, images=None, session_id=None, chat=None):
        answer_fn = None
        chat = chat or self.active_chat()
        if chat is not None:
            images = images or [image]
            answer_fn = lambda text, knowledge: self.answer_chat(photo_id, session_id, images, text, knowledge, chat)
        await self.generate(image, prompt or self.prompt, self.knowledge.snapshot,
                            notify_whatsapp=False, answer_fn=answer_fn)
        result = self.state.snapshot()
        try:
            if result["phase"] in {"ready", "typing", "done"}:
                completed = self.photos.complete_ai(photo_id, result["formatted_response"])
                if self.share_origin:
                    # UNIMPLEMENTED(multi-image-share): the share link and WhatsApp message show
                    # only the first photo of a multi-photo chat.
                    self.schedule_whatsapp(
                        f"{self.share_origin}/share/{completed['share_token']}", image)
            else:
                self.photos.fail(photo_id, result["message"])
        except ValueError:  # The photo was removed while AI was working.
            return
        await self.broadcast_gallery()

    async def answer_chat(self, chat_id, session_id, images, prompt, knowledge, chat=None):
        """First turn of a chat on the selected provider, with knowledge material if any.

        Chosen lecture slides are added after the chat's photos, up to the chat picture limit.
        """
        chat = chat or self.active_chat()
        instruction = CHAT_INSTRUCTION + (f"\n\nAdditional instructions:\n{prompt}" if prompt else "")
        extra, slides = await knowledge_context(knowledge, images[0], prompt, chat.ask,
                                                max(0, CHAT_IMAGE_LIMIT - len(images)))
        return await chat.answer(chat_id, session_id, [*images, *slides], instruction + extra)

    async def commit_knowledge(self, upload, websocket):
        """Describe the upload's slide decks (minutes for a course) and swap in the collection.

        The uploading page gets knowledge_progress messages, then knowledge_status or an error.
        """
        describer = self.describer
        describe = describer.ask_images if describer is not None and describer.available else None

        async def progress(message):
            await self.send_status(websocket, json.dumps(message))

        try:
            status = await upload.commit(self.knowledge, describe, progress)
        except asyncio.CancelledError:
            raise
        except TimeoutError:
            status = {"type": "error", "message": "Reading the lecture slides timed out. Try again."}
        except Exception as error:  # Upload problems and provider failures go back to the page.
            LOGGER.warning("Knowledge upload failed: %s", error)
            status = {"type": "error", "message": str(error)}
        await self.send_status(websocket, json.dumps(status))

    async def broadcast_gallery(self):
        if self.photos is not None:
            await self.broadcast_preview_message({
                "type": "gallery_list", "photos": await asyncio.to_thread(self.photos.list),
            })

    async def stream_control(self):
        await asyncio.gather(*(self.send_status(camera, json.dumps({
            "type": "stream_control", "enabled": bool(self.stream_clients),
        })) for camera in list(self.camera_clients)))
        await asyncio.gather(*(self.send_status(camera, json.dumps({
            "type": "stream_control", "enabled": bool(self.phone_stream_clients),
        })) for camera in list(self.phone_clients)))

    async def camera_presence(self):
        await self.broadcast_preview_message({
            "type": "camera_presence", "phone_connected": bool(self.phone_clients),
        })

    async def connection(self, websocket):
        knowledge_upload = None
        try:
            self.clients.add(websocket)
            is_viewer = (parse_qs(urlsplit(websocket.request.path).query).get("preview") or []) == ["1"]
            if is_viewer:
                self.preview_clients.add(websocket)
            else:
                self.camera_clients.add(websocket)
            await websocket.send(json.dumps(self.state.snapshot()))
            if is_viewer:
                await websocket.send(json.dumps({
                    "type": "camera_state", "staged": self.staged_photo is not None,
                }))
                if self.staged_photo:
                    await self.send_staged_preview(websocket)
            else:
                if self.stream_clients:
                    await websocket.send(json.dumps({"type": "stream_control", "enabled": True}))
            async for raw in websocket:
                try:
                    message = json.loads(raw)
                    if not isinstance(message, dict):
                        raise ValueError("Expected an image or knowledge-base message.")
                    kind = message.get("type")
                    if kind == "camera_presence_request":
                        if not is_viewer:
                            raise ValueError("Only the app page can check camera presence.")
                        await websocket.send(json.dumps({
                            "type": "camera_presence", "phone_connected": bool(self.phone_clients),
                        }))
                        continue
                    if kind == "camera_register":
                        if is_viewer or message.get("source") != "phone":
                            raise ValueError("Invalid phone camera registration.")
                        self.camera_clients.discard(websocket)
                        self.phone_clients.add(websocket)
                        await websocket.send(json.dumps({
                            "type": "stream_control", "enabled": bool(self.phone_stream_clients),
                        }))
                        await self.camera_presence()
                        continue
                    if kind == "stream_subscribe":
                        if not is_viewer:
                            raise ValueError("Only the app page can request a camera stream.")
                        source = message.get("source", "wearable")
                        if source not in {"wearable", "phone"}:
                            raise ValueError("Unknown camera source.")
                        self.stream_clients.discard(websocket)
                        self.phone_stream_clients.discard(websocket)
                        if message.get("enabled") is True:
                            (self.phone_stream_clients if source == "phone" else
                             self.stream_clients).add(websocket)
                        await self.stream_control()
                        continue
                    if kind == "capture_request":
                        if not is_viewer or message.get("source") != "phone":
                            raise ValueError("Only the app page can request a phone photo.")
                        if not self.phone_clients:
                            raise ValueError("Phone camera is not connected.")
                        camera = next(iter(self.phone_clients))
                        await self.send_status(camera, json.dumps({"type": "capture_request"}))
                        continue
                    if kind == "stream_frame":
                        if is_viewer:
                            raise ValueError("Only a camera can send stream frames.")
                        encoded = message.get("data")
                        if not isinstance(encoded, str) or len(encoded) > 140_000:
                            raise ValueError("Invalid camera stream frame.")
                        frame = base64.b64decode(encoded, validate=True)
                        with Image.open(BytesIO(frame)) as image:
                            if image.format != "JPEG" or image.width > 640 or image.height > 480:
                                raise ValueError("Invalid camera stream frame.")
                        payload = json.dumps({"type": "stream_frame", "data": encoded})
                        from_phone = websocket in self.phone_clients
                        viewers = self.phone_stream_clients if from_phone else self.stream_clients
                        await asyncio.gather(*(self.send_status(viewer, payload)
                                               for viewer in list(viewers)))
                        if viewers:
                            self.start_live_check(
                                frame, "phone" if from_phone else "wearable",
                                lambda: list(self.phone_stream_clients if from_phone
                                             else self.stream_clients))
                        continue
                    if kind == "page_probe":
                        # The browser's own camera cannot stream through the PC, so it sends
                        # small frames here and gets the outline for just that tab.
                        if not is_viewer:
                            raise ValueError("Only the app page can send a probe frame.")
                        encoded = message.get("data")
                        if not isinstance(encoded, str) or len(encoded) > 140_000:
                            raise ValueError("Invalid probe frame.")
                        frame = base64.b64decode(encoded, validate=True)
                        try:
                            with Image.open(BytesIO(frame)) as image:
                                if image.format != "JPEG" or image.width > 640 or image.height > 480:
                                    raise ValueError("Invalid probe frame.")
                        except (UnidentifiedImageError, OSError):
                            raise ValueError("Invalid probe frame.") from None
                        self.start_live_check(frame, "device", lambda: [websocket],
                                              key=("device", id(websocket)))
                        continue
                    if kind == "gallery_list":
                        if not is_viewer or self.photos is None:
                            raise ValueError("Photo gallery unavailable.")
                        await websocket.send(json.dumps({
                            "type": "gallery_list", "photos": await asyncio.to_thread(self.photos.list),
                        }))
                        continue
                    if kind == "gallery_get":
                        if not is_viewer or self.photos is None:
                            raise ValueError("Photo gallery unavailable.")
                        photo_id = message.get("id")
                        image = await asyncio.to_thread(self.photos.image, photo_id)
                        await websocket.send(json.dumps({
                            "type": "gallery_photo", "id": photo_id,
                            "data": base64.b64encode(image).decode("ascii"),
                        }))
                        continue
                    if kind == "gallery_remove":
                        if not is_viewer or self.photos is None:
                            raise ValueError("Photo gallery unavailable.")
                        await asyncio.to_thread(self.photos.remove, message.get("id"))
                        if self.chat_provider is not None:
                            await asyncio.to_thread(self.chat_provider.remove, message.get("id"))
                        await self.broadcast_gallery()
                        continue
                    if kind == "gallery_finish":
                        if not is_viewer or self.photos is None:
                            raise ValueError("Photo gallery unavailable.")
                        self.photos.mark_finished(message.get("id"))
                        await self.broadcast_gallery()
                        continue
                    if kind == "gallery_like":
                        if not is_viewer or self.photos is None:
                            raise ValueError("Photo gallery unavailable.")
                        photo_ids = message.get("ids")
                        if photo_ids is None:
                            photo_ids = [message.get("id")]
                        if not isinstance(photo_ids, list) or not photo_ids \
                                or not all(isinstance(item, str) for item in photo_ids):
                            raise ValueError("Choose the photos to send.")
                        prompt = message.get("prompt", "")
                        if not isinstance(prompt, str) or len(prompt) > 8000:
                            raise ValueError("Instructions must be text under 8,000 characters.")
                        chat = self.active_chat()
                        if len(photo_ids) > 1 and chat is None:
                            raise ValueError("Several photos in one chat need Claude Code or OpenRouter.")
                        if len(photo_ids) > MAX_CHAT_PHOTOS or len(set(photo_ids)) != len(photo_ids):
                            raise ValueError(f"Choose 1 to {MAX_CHAT_PHOTOS} different photos.")
                        photo_id = photo_ids[0]
                        for item_id in photo_ids:
                            if self.photos.get(item_id)["state"] != "Pending":
                                raise ValueError("Only pending photos can be sent to AI.")
                        images = [await asyncio.to_thread(self.photos.image, item_id)
                                  for item_id in photo_ids]
                        if not self.state.begin():
                            raise ValueError("Wait for the current AI request to finish.")
                        session_id = chat.start_session() if chat else None
                        if len(photo_ids) > 1:
                            self.photos.processing_group(photo_ids, session_id)
                        else:
                            self.photos.processing(photo_id)
                        self.job = asyncio.create_task(self.generate_gallery(
                            photo_id, images[0], prompt, images, session_id, chat))
                        await self.broadcast_gallery()
                        continue
                    if kind == "capture_photo":
                        if is_viewer or self.photos is None:
                            raise ValueError("Only the wearable can capture a gallery photo.")
                        encoded = message.get("data")
                        if not isinstance(encoded, str):
                            raise ValueError("Missing image data.")
                        image = await asyncio.to_thread(normalize_image,
                                                        base64.b64decode(encoded, validate=True))
                        item = await asyncio.to_thread(self.photos.add, image)
                        await websocket.send(json.dumps({
                            "type": "gallery_captured", "id": item["id"],
                        }))
                        await self.broadcast_gallery()
                        continue
                    if kind in {"provider_config", "provider_set"}:
                        if not is_viewer or self.selector is None:
                            raise ValueError("Provider switching is unavailable.")
                        if kind == "provider_set":
                            status = self.selector.select(message.get("provider"))
                            await self.broadcast_preview_message(status)
                        else:
                            await websocket.send(json.dumps(self.selector.status()))
                        continue
                    if kind == "knowledge_status":
                        await websocket.send(json.dumps(self.knowledge.status()))
                        continue
                    if kind == "whatsapp_config":
                        if not is_viewer:
                            raise ValueError("Only the app page can read WhatsApp settings.")
                        available = self.whatsapp is not None and bool(self.token)
                        await websocket.send(json.dumps(self.whatsapp.status(available) if available else {
                            "type": "whatsapp_config", "available": False, "numbers": [],
                        }))
                        continue
                    if kind == "whatsapp_set":
                        if not is_viewer or self.whatsapp is None or not self.token:
                            raise ValueError("WhatsApp settings require the hosted PC connection.")
                        await websocket.send(json.dumps(self.whatsapp.set_numbers(message.get("numbers"))))
                        continue
                    if kind in {"knowledge_begin", "knowledge_replace", "knowledge_clear"} \
                            and self.knowledge_job is not None and not self.knowledge_job.done():
                        raise ValueError("Lecture slides are still being read. Wait for that upload to finish.")
                    if kind == "knowledge_begin":
                        knowledge_upload = KnowledgeUpload()
                        await websocket.send(json.dumps({"type": "knowledge_ack"}))
                        continue
                    if kind == "knowledge_cancel":
                        knowledge_upload = None
                        await websocket.send(json.dumps({"type": "knowledge_ack"}))
                        continue
                    if kind in {"knowledge_file_begin", "knowledge_chunk",
                                "knowledge_file_end", "knowledge_commit"}:
                        if knowledge_upload is None:
                            raise ValueError("Start a knowledge upload first.")
                        if kind == "knowledge_file_begin":
                            knowledge_upload.begin_file(message.get("name"))
                        elif kind == "knowledge_chunk":
                            knowledge_upload.append(message.get("data"))
                        elif kind == "knowledge_file_end":
                            await asyncio.to_thread(knowledge_upload.finish_file)
                        else:
                            if self.knowledge_job is not None and not self.knowledge_job.done():
                                raise ValueError("Lecture slides are still being read. "
                                                 "Wait for that upload to finish.")
                            upload, knowledge_upload = knowledge_upload, None
                            self.knowledge_job = asyncio.create_task(
                                self.commit_knowledge(upload, websocket))
                            continue
                        await websocket.send(json.dumps({"type": "knowledge_ack"}))
                        continue
                    if kind == "knowledge_replace":
                        status = await asyncio.to_thread(self.knowledge.replace,
                                                         message.get("files"))
                        await websocket.send(json.dumps(status))
                        continue
                    if kind == "knowledge_clear":
                        await websocket.send(json.dumps(self.knowledge.clear()))
                        continue
                    if kind == "submit_camera":
                        if not is_viewer:
                            raise ValueError("Only the app page can submit a camera photo.")
                        prompt = message.get("prompt", "")
                        if not isinstance(prompt, str) or len(prompt) > 8000:
                            raise ValueError("Instructions must be text under 8,000 characters.")
                        staged = self.staged_photo
                        if not staged or message.get("capture_id") != staged.capture_id:
                            raise ValueError("That camera photo is no longer available. Take another photo.")
                        if not self.state.begin():
                            raise ValueError("Finish or pause typing, or wait for the current request.")
                        request_id = self.state.snapshot()["request_id"]
                        self.active_camera_request = (request_id, staged.owner)
                        await self.send_status(staged.owner, json.dumps({
                            "type": "camera_submitted", "request_id": request_id,
                        }))
                        self.staged_photo = None
                        self.job = asyncio.create_task(self.generate(
                            staged.image, prompt or self.prompt, self.knowledge.snapshot,
                            normalized=True))
                        await self.broadcast_preview_message({
                            "type": "camera_submitted", "capture_id": staged.capture_id,
                            "request_id": request_id,
                        })
                        continue
                    if kind == "discard_camera":
                        if not is_viewer:
                            raise ValueError("Only the app page can discard a camera photo.")
                        staged = self.staged_photo
                        if not staged or message.get("capture_id") != staged.capture_id:
                            raise ValueError("That camera photo is no longer available.")
                        self.staged_photo = None
                        await self.broadcast_preview_message({
                            "type": "camera_discarded", "capture_id": staged.capture_id,
                        })
                        await self.send_status(staged.owner, json.dumps({
                            "type": "error", "message": "Camera photo discarded",
                        }))
                        continue
                    if kind != "image":
                        raise ValueError("Expected an image or knowledge-base message.")
                    prompt = message.get("prompt", "")
                    if not isinstance(prompt, str) or len(prompt) > 8000:
                        raise ValueError("Instructions must be text under 8,000 characters.")
                    encoded = message.get("data")
                    if not isinstance(encoded, str):
                        raise ValueError("Missing image data.")
                    data = base64.b64decode(encoded, validate=True)
                    if len(data) > MAX_IMAGE_BYTES:
                        raise ValueError("Image exceeds 10 MB.")
                    if is_viewer or not self.manual_camera_submit:
                        if not self.submit(data, prompt):
                            raise ValueError("Finish or pause typing, or wait for the current request.")
                    else:
                        await self.stage_camera(data, websocket)
                except (ValueError, TypeError, binascii.Error) as error:
                    await websocket.send(json.dumps({"type": "error", "message": str(error)}))
        except ConnectionClosed:
            pass
        finally:
            self.clients.discard(websocket)
            self.preview_clients.discard(websocket)
            self.camera_clients.discard(websocket)
            was_phone = websocket in self.phone_clients
            self.phone_clients.discard(websocket)
            if was_phone:
                await self.camera_presence()
            if websocket in self.stream_clients or websocket in self.phone_stream_clients:
                self.stream_clients.discard(websocket)
                self.phone_stream_clients.discard(websocket)
                await self.stream_control()

    async def stage_camera(self, data, owner):
        self.capture_id += 1
        capture_id = self.capture_id
        image = await asyncio.to_thread(normalize_image, data)
        thumbnail = await asyncio.to_thread(preview_jpeg, image)
        if capture_id != self.capture_id:
            return
        replaced = self.staged_photo
        self.staged_photo = StagedPhoto(capture_id, image, thumbnail, owner)
        if replaced and replaced.owner is not owner:
            await self.send_status(replaced.owner, json.dumps({
                "type": "error", "message": "Camera photo replaced by a new upload",
            }))
        await self.broadcast_preview_message(self.staged_preview_message())
        if self.page_checker is not None:
            task = asyncio.create_task(self.run_page_check(capture_id))
            self.page_check_tasks.add(task)
            task.add_done_callback(self.page_check_tasks.discard)

    def staged_preview_message(self):
        staged = self.staged_photo
        return {
            "type": "image_preview", "staged": True, "capture_id": staged.capture_id,
            "request_id": self.state.snapshot()["request_id"] + 1,
            "data": base64.b64encode(staged.thumbnail).decode("ascii"),
        }

    def start_live_check(self, frame, source, viewers, key=None):
        """Check one live frame for the page outline without queueing: while a check for the
        same camera is running, new frames are skipped."""
        key = key or source
        if self.live_checker is None or key in self.live_busy:
            return
        self.live_busy.add(key)
        task = asyncio.create_task(self.run_live_check(frame, source, viewers, key))
        self.page_check_tasks.add(task)
        task.add_done_callback(self.page_check_tasks.discard)

    async def run_live_check(self, frame, source, viewers, key):
        try:
            try:
                corners = await asyncio.wait_for(
                    asyncio.to_thread(self.live_checker, frame), PAGE_CHECK_TIMEOUT)
            except Exception:  # includes the timeout; never log image data
                LOGGER.warning("Live page check failed")
                corners = None
            payload = json.dumps({
                "type": "page_live", "source": source,
                "corners": None if corners is None else [list(point) for point in corners],
            })
            await asyncio.gather(*(self.send_status(viewer, payload) for viewer in viewers()))
        finally:
            self.live_busy.discard(key)

    async def run_page_check(self, capture_id):
        staged = self.staged_photo
        if staged is None or staged.capture_id != capture_id:
            return
        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(self.page_checker, staged.image), PAGE_CHECK_TIMEOUT)
            message = {"type": "page_check", "capture_id": capture_id, **asdict(result)}
        except Exception:  # includes the timeout; never log image data
            LOGGER.warning("Page check failed")
            message = {"type": "page_check", "capture_id": capture_id,
                       "ok": None, "corners": None}
        current = self.staged_photo
        if current is None or current.capture_id != capture_id:
            return  # replaced, discarded or submitted while the check ran
        current.page = message
        await self.broadcast_preview_message(message)

    async def send_staged_preview(self, websocket):
        await self.send_status(websocket, json.dumps(self.staged_preview_message()))
        if self.staged_photo.page is not None:
            await self.send_status(websocket, json.dumps(self.staged_photo.page))

    async def broadcast_preview_message(self, message):
        viewers = list(self.preview_clients)
        if not viewers:
            return
        payload = json.dumps(message)
        await asyncio.gather(*(self.send_status(viewer, payload) for viewer in viewers))

    async def publish_preview(self, image):
        if not self.preview_clients:
            return
        thumbnail = await asyncio.to_thread(preview_jpeg, image)
        await self.broadcast_preview_message({
            "type": "image_preview",
            "request_id": self.state.snapshot()["request_id"],
            "data": base64.b64encode(thumbnail).decode("ascii"),
        })

    async def publish_now(self):
        snapshot = json.dumps(self.state.snapshot())
        self.last_snapshot = snapshot
        clients = self.status_clients()
        if clients:
            await asyncio.gather(*(self.send_status(client, snapshot) for client in clients))

    def status_clients(self):
        waiting_camera = self.staged_photo.owner if self.staged_photo else None
        current_id = self.state.snapshot()["request_id"]
        return [client for client in self.clients
                if client is not waiting_camera or self.active_camera_request ==
                (current_id, client)]

    async def publish(self):
        while True:
            snapshot = json.dumps(self.state.snapshot())
            if snapshot != self.last_snapshot:
                self.last_snapshot = snapshot
                clients = self.status_clients()
                if clients:
                    await asyncio.gather(*(self.send_status(client, snapshot) for client in clients))
            await asyncio.sleep(0.1)

    async def send_status(self, client, snapshot):
        try:
            await asyncio.wait_for(client.send(snapshot), 2)
        except (ConnectionClosed, TimeoutError):
            self.clients.discard(client)
            await client.close()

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
            if self.photos is None:
                return connection.respond(HTTPStatus.NOT_FOUND, "Not found\n")
            parts = path.strip("/").split("/")
            if len(parts) not in {2, 3} or (len(parts) == 3 and parts[2] != "image"):
                return connection.respond(HTTPStatus.NOT_FOUND, "Not found\n")
            try:
                item = self.photos.shared(parts[1])
                if len(parts) == 3:
                    body = self.photos.shared_image(parts[1])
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
            if self.job and not self.job.done():
                self.job.cancel()
                with suppress(asyncio.CancelledError):
                    await self.job
            for task in self.whatsapp_tasks:
                task.cancel()
            if self.whatsapp_tasks:
                await asyncio.gather(*self.whatsapp_tasks, return_exceptions=True)
