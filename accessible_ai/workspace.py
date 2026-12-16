import asyncio
import base64
import binascii
from contextlib import suppress
from dataclasses import asdict
import json
import logging
import time

from PIL import Image, UnidentifiedImageError
from io import BytesIO
from websockets.exceptions import ConnectionClosed

from .accounts import PAIRING_TTL
from .answer_text import typing_text
from .claude import CHAT_IMAGE_LIMIT, CHAT_INSTRUCTION
from .images import MAX_IMAGE_BYTES, StagedPhoto, normalize_image, preview_jpeg
from .knowledge import KnowledgeUpload, knowledge_context
from .photos import MAX_CHAT_PHOTOS


PAGE_CHECK_TIMEOUT = 5.0
MAX_LIVE_CHECKS = 2
BUSY = "The server is busy. Try again in a moment."
LOGGER = logging.getLogger("accessible_ai.server")  # unchanged logger name for existing log filters


class Workspace:
    """One person's state and message handling. Shared services live on the Application."""

    def __init__(self, app, user_id, state, photos, knowledge):
        self.app = app
        self.user_id = user_id
        self.state = state
        self.photos = photos
        self.knowledge = knowledge
        self.knowledge_job = None
        self.job = None
        self.staged_photo = None  # StagedPhoto; never persisted.
        self.active_camera_request = None  # (request_id, owner); may coexist with a staged photo.
        self.capture_id = 0
        self.last_snapshot = None
        self.clients = set()  # every socket of this person (status broadcast)
        self.viewers = set()
        self.phones = {}  # registration order; the last one is the camera target
        self.phone_stream_clients = set()
        self.live_busy = set()  # live-check keys with a check running; extra frames are dropped
        self.page_check_tasks = set()
        self.whatsapp_tasks = set()

    def begin_request(self):
        """Take a global AI slot and start this person's request.

        Raises ValueError(BUSY) when the server-wide limit is full; returns False when this
        workspace is already generating."""
        if not self.app.reserve_ai_slot():
            raise ValueError(BUSY)
        if not self.state.begin():
            self.app.release_ai_slot()
            return False
        return True

    def submit(self, data=None, prompt=None, normalized=False):
        try:
            if not self.begin_request():
                return False
        except ValueError:
            return False
        self.job = asyncio.create_task(self.generate(data, prompt or self.app.prompt,
                                                     self.knowledge.snapshot, normalized))
        return True

    def schedule_whatsapp(self, answer, image):
        if self.user_id != "owner":
            return
        if self.app.whatsapp is None or not self.app.token or not self.app.whatsapp.numbers:
            return
        recipients = tuple(self.app.whatsapp.numbers)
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
        await self.app.whatsapp.deliver(answer, self.broadcast_preview_message, recipients, photo)

    async def generate(self, data, prompt, knowledge, normalized=False, notify_whatsapp=False,
                       answer_fn=None):
        try:
            await self.publish_now()
            if data is None:
                if self.app.capture is None:
                    raise ValueError("Desktop capture is disabled.")
                data = await asyncio.to_thread(self.app.capture)
            image = data if normalized else await asyncio.to_thread(normalize_image, data)
            if not normalized:
                await self.publish_preview(image)
            if answer_fn is not None:
                answer = await answer_fn(prompt, knowledge)
            elif not knowledge.empty:
                answer = await self.app.provider.generate(image, prompt, knowledge)
            else:
                answer = await self.app.provider.generate(image, prompt)
            self.state.ready(typing_text(answer), formatted=answer)
            self.app.record_answer(self.user_id)
            if notify_whatsapp:
                self.schedule_whatsapp(answer, image)
        except TimeoutError:
            self.state.fail("AI request timed out. Try again or increase --timeout.")
            self.app.record_answer(self.user_id)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            LOGGER.warning("Image request failed: %s", error)
            self.state.fail(str(error))
            self.app.record_answer(self.user_id)
        finally:
            self.app.release_ai_slot()

    async def generate_gallery(self, photo_id, image, prompt, images=None, session_id=None, chat=None):
        answer_fn = None
        chosen = []
        chat = chat or self.app.active_chat()
        if chat is not None:
            images = images or [image]
            answer_fn = lambda text, knowledge: self.answer_chat(
                photo_id, session_id, images, text, knowledge, chat, record_ids=chosen)
        knowledge = self.knowledge.snapshot
        await self.generate(image, prompt or self.app.prompt, knowledge,
                            notify_whatsapp=False, answer_fn=answer_fn)
        result = self.state.snapshot()
        try:
            if result["phase"] in {"ready", "typing", "done"}:
                # Without a chat no ids were chosen; an empty generation makes follow-ups select.
                completed = self.photos.complete_ai(photo_id, result["formatted_response"], chosen,
                                                    knowledge.generation if answer_fn else "")
                if self.app.share_origin:
                    # UNIMPLEMENTED(multi-image-share): the share link and WhatsApp message show
                    # only the first photo of a multi-photo chat.
                    self.schedule_whatsapp(
                        f"{self.app.share_origin}/share/{completed['share_token']}", image)
            else:
                self.photos.fail(photo_id, result["message"])
        except ValueError:  # The photo was removed while AI was working.
            return
        await self.broadcast_gallery()

    async def generate_follow_up(self, photo_id, images, question, chat):
        item = self.photos.get(photo_id)
        first_answer, turns = item["answer"], list(item.get("turns", []))

        async def answer_fn(text, knowledge):
            # Stored ids are positions in the Knowledge Base the first answer used; after a
            # re-upload (or with no stored ids) they mean nothing, so select again.
            stored, generation = item.get("knowledge_ids"), item.get("knowledge_generation", "")
            reuse = stored is not None and generation and generation == knowledge.generation
            material = await knowledge_context(
                knowledge, images[0], text, chat.ask, max(0, CHAT_IMAGE_LIMIT - len(images)),
                chosen=list(stored) if reuse else None)
            return await chat.follow_up(photo_id, item.get("session_id"), [*images, *material.pictures],
                                        CHAT_INSTRUCTION, first_answer, turns, text + material.text)

        await self.generate(images[0], question, self.knowledge.snapshot, notify_whatsapp=False,
                            answer_fn=answer_fn)
        result = self.state.snapshot()
        try:
            if result["phase"] in {"ready", "typing", "done"}:
                self.photos.complete_follow_up(photo_id, result["formatted_response"])
            else:
                self.photos.fail_follow_up(photo_id, result["message"])
        except ValueError:  # The chat was removed while AI was working.
            return
        await self.broadcast_gallery()

    async def answer_chat(self, chat_id, session_id, images, prompt, knowledge, chat=None, record_ids=None):
        """First turn of a chat; chosen slides are added after the chat's photos."""
        chat = chat or self.app.active_chat()
        instruction = CHAT_INSTRUCTION + (f"\n\nAdditional instructions:\n{prompt}" if prompt else "")
        material = await knowledge_context(knowledge, images[0], prompt, chat.ask,
                                           max(0, CHAT_IMAGE_LIMIT - len(images)))
        if record_ids is not None:
            record_ids.extend(material.ids)
        return await chat.answer(chat_id, session_id, [*images, *material.pictures],
                                 instruction + material.text)

    async def commit_knowledge(self, upload, websocket):
        """Check and store an upload; the page gets knowledge_progress, then status or an error."""
        async def progress(message):
            await self.send_status(websocket, json.dumps(message))
        try:
            status = await upload.commit(self.knowledge, progress)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            LOGGER.warning("Knowledge upload refused: %s", type(error).__name__)
            # PackError and extraction errors are ValueErrors written for the page; anything
            # else (an OSError with a server path, say) gets a fixed message.
            status = {"type": "error", "message": str(error) if isinstance(error, ValueError)
                      else "The Knowledge Base could not be updated. Please try again."}
        await self.send_status(websocket, json.dumps(status))

    async def broadcast_gallery(self):
        if self.photos is not None:
            await self.broadcast_preview_message({
                "type": "gallery_list", "photos": await asyncio.to_thread(self.photos.list),
            })

    async def stream_control(self):
        await asyncio.gather(*(self.send_status(camera, json.dumps({
            "type": "stream_control", "enabled": bool(self.phone_stream_clients),
        })) for camera in list(self.phones)))

    async def camera_presence(self):
        await self.broadcast_preview_message({
            "type": "camera_presence", "phone_connected": bool(self.phones),
        })

    async def connection(self, websocket, connection_id, is_viewer):
        knowledge_upload = None
        opened = time.monotonic()
        try:
            self.clients.add(websocket)
            LOGGER.info("connection %s opened role=%s user=%s", connection_id,
                        "viewer" if is_viewer else "camera", self.user_id)
            if is_viewer:
                self.viewers.add(websocket)
            await websocket.send(json.dumps(self.state.snapshot()))
            if is_viewer:
                await websocket.send(json.dumps({
                    "type": "camera_state", "staged": self.staged_photo is not None,
                }))
                if self.staged_photo:
                    await self.send_staged_preview(websocket)
            async for raw in websocket:
                try:
                    message = json.loads(raw)
                    if not isinstance(message, dict):
                        raise ValueError("Expected an image or knowledge-base message.")
                    kind = message.get("type")
                    if not is_viewer and websocket not in self.phones \
                            and kind != "camera_register":
                        raise ValueError("Register as the phone camera first.")
                    if kind == "camera_presence_request":
                        if not is_viewer:
                            raise ValueError("Only the app page can check camera presence.")
                        await websocket.send(json.dumps({
                            "type": "camera_presence", "phone_connected": bool(self.phones),
                        }))
                        continue
                    if kind == "pairing_request":
                        if not is_viewer:
                            raise ValueError("Only the app page can pair a camera phone.")
                        code = self.app.new_pairing(self.user_id)
                        await websocket.send(json.dumps({
                            "type": "pairing_link", "path": f"/pair/{code}", "expires_in": PAIRING_TTL,
                        }))
                        continue
                    if kind == "camera_register":
                        if is_viewer or message.get("source") != "phone":
                            raise ValueError("Invalid phone camera registration.")
                        self.phones.pop(websocket, None)
                        self.phones[websocket] = None
                        LOGGER.info("connection %s registered as phone user=%s", connection_id,
                                    self.user_id)
                        await websocket.send(json.dumps({
                            "type": "stream_control", "enabled": bool(self.phone_stream_clients),
                        }))
                        await self.camera_presence()
                        continue
                    if kind == "stream_subscribe":
                        if not is_viewer:
                            raise ValueError("Only the app page can request a camera stream.")
                        source = message.get("source", "phone")
                        if source != "phone":
                            raise ValueError("Unknown camera source.")
                        self.phone_stream_clients.discard(websocket)
                        if message.get("enabled") is True:
                            self.phone_stream_clients.add(websocket)
                        await self.stream_control()
                        continue
                    if kind == "capture_request":
                        if not is_viewer or message.get("source") != "phone":
                            raise ValueError("Only the app page can request a phone photo.")
                        if not self.phones:
                            raise ValueError("Phone camera is not connected.")
                        camera = next(reversed(self.phones))  # the most recently registered phone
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
                        viewers = self.phone_stream_clients
                        await asyncio.gather(*(self.send_status(viewer, payload)
                                               for viewer in list(viewers)))
                        if viewers:
                            self.start_live_check(
                                frame, "phone", lambda: list(self.phone_stream_clients))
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
                        if self.app.chat_provider is not None:
                            await asyncio.to_thread(self.app.chat_provider.remove, message.get("id"))
                        await self.broadcast_gallery()
                        continue
                    if kind == "gallery_follow_up":
                        if not is_viewer or self.photos is None:
                            raise ValueError("Photo gallery unavailable.")
                        photo_id, question = message.get("id"), message.get("text")
                        if not isinstance(photo_id, str) or not isinstance(question, str)                                 or not question.strip() or len(question) > 8000:
                            raise ValueError("Questions must be text under 8,000 characters.")
                        question = question.strip()
                        chat = self.app.active_chat()
                        if chat is None:
                            raise ValueError("Follow-up questions need Claude Code or OpenRouter.")
                        item = self.photos.get(photo_id)
                        images = [await asyncio.to_thread(self.photos.image, item_id)
                                  for item_id in item.get("photo_ids", [photo_id])]
                        self.photos.begin_follow_up(photo_id, question)
                        try:
                            started = self.begin_request()
                        except ValueError:
                            self.photos.fail_follow_up(photo_id, "")
                            raise
                        if not started:
                            self.photos.fail_follow_up(photo_id, "")
                            raise ValueError("Wait for the current AI request to finish.")
                        self.job = asyncio.create_task(
                            self.generate_follow_up(photo_id, images, question, chat))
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
                        chat = self.app.active_chat()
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
                        if not self.begin_request():
                            raise ValueError("Wait for the current AI request to finish.")
                        session_id = chat.start_session() if chat else None
                        if len(photo_ids) > 1:
                            self.photos.processing_group(photo_ids, session_id)
                        else:
                            self.photos.processing(photo_id, session_id)
                        self.job = asyncio.create_task(self.generate_gallery(
                            photo_id, images[0], prompt, images, session_id, chat))
                        await self.broadcast_gallery()
                        continue
                    if kind == "capture_photo":
                        # The app page (viewer socket) and a registered phone add gallery photos.
                        if self.photos is None:
                            raise ValueError("Only the phone camera can add a gallery photo.")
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
                        if not is_viewer or self.app.selector is None:
                            raise ValueError("Provider switching is unavailable.")
                        if kind == "provider_set":
                            if self.user_id != "owner":
                                raise ValueError("Provider switching is only available to the owner.")
                            status = self.app.selector.select(message.get("provider"))
                            await self.broadcast_preview_message(status)
                        else:
                            await websocket.send(json.dumps(self.app.selector.status()))
                        continue
                    if kind == "knowledge_status":
                        await websocket.send(json.dumps(self.knowledge.status()))
                        continue
                    if kind == "whatsapp_config":
                        if not is_viewer:
                            raise ValueError("Only the app page can read WhatsApp settings.")
                        available = (self.user_id == "owner" and self.app.whatsapp is not None
                                     and bool(self.app.token))
                        await websocket.send(json.dumps(self.app.whatsapp.status(available) if available else {
                            "type": "whatsapp_config", "available": False, "numbers": [],
                        }))
                        continue
                    if kind == "whatsapp_set":
                        if self.user_id != "owner":
                            raise ValueError("WhatsApp is only available to the owner.")
                        if not is_viewer or self.app.whatsapp is None or not self.app.token:
                            raise ValueError("WhatsApp settings require the hosted PC connection.")
                        await websocket.send(json.dumps(self.app.whatsapp.set_numbers(message.get("numbers"))))
                        continue
                    if kind in {"knowledge_begin", "knowledge_replace", "knowledge_clear", "knowledge_commit"} \
                            and self.knowledge_job is not None and not self.knowledge_job.done():
                        raise ValueError("The last knowledge upload is still being prepared. Wait for it to finish.")
                    if kind == "knowledge_begin":
                        if knowledge_upload is not None:
                            await asyncio.to_thread(knowledge_upload.close)
                        knowledge_upload = KnowledgeUpload(self.knowledge.upload_folder)
                        await websocket.send(json.dumps({"type": "knowledge_ack"}))
                        continue
                    if kind == "knowledge_cancel":
                        if knowledge_upload is not None:
                            await asyncio.to_thread(knowledge_upload.close)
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
                            upload, knowledge_upload = knowledge_upload, None
                            self.knowledge_job = asyncio.create_task(self.commit_knowledge(upload, websocket))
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
                        if not self.begin_request():
                            raise ValueError("Finish or pause typing, or wait for the current request.")
                        request_id = self.state.snapshot()["request_id"]
                        self.active_camera_request = (request_id, staged.owner)
                        await self.send_status(staged.owner, json.dumps({
                            "type": "camera_submitted", "request_id": request_id,
                        }))
                        self.staged_photo = None
                        self.job = asyncio.create_task(self.generate(
                            staged.image, prompt or self.app.prompt, self.knowledge.snapshot,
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
                    if is_viewer:
                        if not self.submit(data, prompt):
                            raise ValueError("Finish or pause typing, or wait for the current request.")
                    else:
                        await self.stage_camera(data, websocket)
                except (ValueError, TypeError, binascii.Error) as error:
                    await websocket.send(json.dumps({"type": "error", "message": str(error)}))
        except ConnectionClosed:
            pass
        finally:
            if knowledge_upload is not None:  # an unfinished upload: remove its spooled files
                knowledge_upload.close()
            self.clients.discard(websocket)
            self.viewers.discard(websocket)
            was_phone = websocket in self.phones
            LOGGER.info("connection %s closed role=%s after %.1fs code=%s user=%s", connection_id,
                        "viewer" if is_viewer else ("phone" if was_phone else "camera"),
                        time.monotonic() - opened, websocket.close_code, self.user_id)
            self.phones.pop(websocket, None)
            if was_phone:
                await self.camera_presence()
            if websocket in self.phone_stream_clients:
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
        if self.app.page_checker is not None:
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
        if self.app.live_checker is None or key in self.live_busy \
                or self.app.live_running >= MAX_LIVE_CHECKS:
            return
        self.live_busy.add(key)
        self.app.live_running += 1
        task = asyncio.create_task(self.run_live_check(frame, source, viewers, key))
        self.page_check_tasks.add(task)
        task.add_done_callback(self.page_check_tasks.discard)

    async def run_live_check(self, frame, source, viewers, key):
        try:
            try:
                corners = await asyncio.wait_for(
                    asyncio.to_thread(self.app.live_checker, frame), PAGE_CHECK_TIMEOUT)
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
            self.app.live_running -= 1

    async def run_page_check(self, capture_id):
        staged = self.staged_photo
        if staged is None or staged.capture_id != capture_id:
            return
        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(self.app.page_checker, staged.image), PAGE_CHECK_TIMEOUT)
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
        viewers = list(self.viewers)
        if not viewers:
            return
        payload = json.dumps(message)
        await asyncio.gather(*(self.send_status(viewer, payload) for viewer in viewers))

    async def publish_preview(self, image):
        if not self.viewers:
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

    async def send_status(self, client, snapshot):
        try:
            await asyncio.wait_for(client.send(snapshot), 2)
        except (ConnectionClosed, TimeoutError) as error:
            if isinstance(error, TimeoutError):
                LOGGER.info("connection %s closed by server: a send took over 2s",
                            self.app.connection_ids.get(client, "unknown"))
            self.clients.discard(client)
            await client.close()

    async def publish_if_changed(self):
        snapshot = json.dumps(self.state.snapshot())
        if snapshot != self.last_snapshot:
            self.last_snapshot = snapshot
            clients = self.status_clients()
            if clients:
                await asyncio.gather(*(self.send_status(client, snapshot) for client in clients))

    async def close(self):
        """Stop this person's background work (server shutdown)."""
        if self.job and not self.job.done():
            self.job.cancel()
            with suppress(asyncio.CancelledError):
                await self.job
        for task in self.whatsapp_tasks:
            task.cancel()
        if self.whatsapp_tasks:
            await asyncio.gather(*self.whatsapp_tasks, return_exceptions=True)
