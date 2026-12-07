# Multi-Image Chat Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Sending several collected pictures from ClearLens creates one chat with one AI answer about all of them, instead of one chat per picture.

**Architecture:** Builds on `docs/superpowers/plans/2026-12-07-chat-conversations-text-and-follow-up.md`, which must be finished first. A photo chat already stores `photo_ids` as a list and the provider already accepts `images: list[bytes]`. This plan adds a provider entry point for several images on the first turn, lifts the one-photo limit in `start_photo_chat`, and changes the client to send all collected photos in one `chat_send_photos` message. Follow-ups already replay all of a chat's images.

**Tech Stack:** Python 3.11+ (`asyncio`, `websockets`, `unittest`), Codex CLI, Claude Code CLI, Next.js static export in `web-ui/`, Playwright.

## Global Constraints

- Prerequisite: the chat-conversations plan is merged on this branch (`ChatStore`, `chat_send_photos`, `Codex.ask(images, ...)`, `converse`).
- Work in a git worktree. Never push to `main`. Do not run `scripts/host_cloudflare.py`, deploy the Worker, or change DNS.
- A chat holds at most `MAX_CHAT_IMAGES = 8` photos. Each image is already limited to 10 MB and 2048 px on its longest side by `normalize_image`.
- Do not log or persist image bytes or answer text beyond the existing stores; temporary provider files are removed after each request.
- Single-photo behaviour must stay byte-identical: same instruction text, same `provider.generate(image, prompt[, knowledge])` call.
- Remove the `UNIMPLEMENTED(multi-image-chat)` markers when done. Add `UNIMPLEMENTED(multi-image-share)` where noted in Task 2.
- Cloud mode stays out of scope.

## File Structure

| File | Responsibility |
| --- | --- |
| `accessible_ai/pipeline.py` | `CodexAnswer.generate_many(images, prompt, knowledge=None)`; `generate` delegates to it. |
| `accessible_ai/chats.py` | `photo_message(count)` default first message. |
| `accessible_ai/server.py` | `MAX_CHAT_IMAGES`; `start_photo_chat` accepts 1 to 8 ids; `answer_chat` picks `generate` or `generate_many`. |
| `web-ui/lib/backend.ts`, `web-ui/components/AccessibleAiApp.tsx`, `ChatDetailView.tsx` | One request for all collected photos; gallery viewer shows every image. |
| `tests/test_pipeline.py`, `tests/test_chats.py`, `tests/test_server.py`, `tests/e2e_clearlens.py` | Tests for the above. |

---

### Task 1: Provider answers several images in one request

**Files:**
- Modify: `accessible_ai/pipeline.py` (`CodexAnswer.generate`)
- Test: `tests/test_pipeline.py`

**Interfaces:**
- Consumes: `CodexAnswer._ask(images, prompt)`, `KNOWLEDGE_QUERY_PROMPT`, `KNOWLEDGE_NOTE`, `KnowledgeSnapshot` (`.documents`, `.total_chars`, `.relevant_context`).
- Produces: `async CodexAnswer.generate_many(images: list[bytes], prompt: str, knowledge=None) -> str`. `generate(image, prompt, knowledge=None)` returns `await self.generate_many([image], prompt, knowledge)`. With exactly one image the instruction text is unchanged from today.

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_pipeline.py`:

```python
class MultiImageTests(unittest.IsolatedAsyncioTestCase):
    async def test_several_images_are_sent_together_and_numbered_in_the_instruction(self):
        provider = CodexAnswer()
        provider._ask = AsyncMock(return_value="Both")
        self.assertEqual(await provider.generate_many([b"one", b"two"], "Compare them"), "Both")
        images, prompt = provider._ask.await_args.args
        self.assertEqual(images, [b"one", b"two"])
        self.assertIn("2 attached images", prompt)
        self.assertIn("in the order given", prompt)
        self.assertIn("Compare them", prompt)

    async def test_one_image_keeps_the_original_instruction(self):
        provider = CodexAnswer()
        provider._ask = AsyncMock(return_value="One")
        await provider.generate_many([b"one"], "Solve")
        prompt = provider._ask.await_args.args[1]
        self.assertIn("Answer the question or task in the attached image directly.", prompt)
        self.assertNotIn("attached images", prompt)

    async def test_large_knowledge_base_builds_its_query_from_all_images(self):
        with tempfile.TemporaryDirectory() as directory:
            knowledge = KnowledgeBase(Path(directory) / "k.json")
            knowledge.replace([{"name": "big.txt", "data": base64.b64encode(("word " * 4000).encode()).decode()}])
            provider = CodexAnswer()
            provider._ask = AsyncMock(side_effect=["search words", "Final"])
            await provider.generate_many([b"a", b"b"], "Question", knowledge.snapshot)
            first_images = provider._ask.await_args_list[0].args[0]
            self.assertEqual(first_images, [b"a", b"b"])
```

If the existing knowledge tests in this file build their documents differently, copy that shape instead.

- [ ] **Step 2: Run to see them fail**

Run: `python -m unittest tests.test_pipeline -v`
Expected: FAIL with `AttributeError: ... has no attribute 'generate_many'`.

- [ ] **Step 3: Implement**

In `accessible_ai/pipeline.py` rename the current `generate` body to `generate_many` and take `images`:

```python
    async def generate(self, image, prompt, knowledge=None):
        return await self.generate_many([image], prompt, knowledge)

    async def generate_many(self, images, prompt, knowledge=None):
        if self.demo:
            return DEMO_ANSWER
        if len(images) == 1:
            subject = "Answer the question or task in the attached image directly."
        else:
            subject = (
                f"Answer the question or task in the {len(images)} attached images directly, "
                "treating them as one set in the order given."
            )
        instruction = (
            f"{subject} Follow the user's "
            "additional instructions. Return only the answer in Markdown. For a multi-step "
            "solution, use a short claim or result, numbered steps with meaningful labels, "
            "and a clear conclusion. Put substantial equations on their own lines. Write math "
            "as LaTeX between $...$ or $$...$$; do not use raw HTML. Keep a simple answer "
            "short without unnecessary sections.\n\n"
            f"Additional instructions:\n{prompt}"
        )
```

Keep the knowledge block that follows exactly as it is, but change `await self._ask(image, KNOWLEDGE_QUERY_PROMPT)` to `await self._ask(images, KNOWLEDGE_QUERY_PROMPT)` and the final `return await self._ask(image, instruction)` to `return await self._ask(images, instruction)`. The existing single-image tests must still pass unmodified (they call `generate`).

- [ ] **Step 4: Run the tests**

Run: `python -m unittest tests.test_pipeline -v`
Expected: PASS (new and existing).

- [ ] **Step 5: Commit**

```bash
git add accessible_ai/pipeline.py tests/test_pipeline.py
git commit -m "Let the AI provider answer several images at once"
```

---

### Task 2: Server accepts one chat with up to eight photos

**Files:**
- Modify: `accessible_ai/chats.py`, `accessible_ai/server.py`
- Test: `tests/test_chats.py`, `tests/test_server.py`

**Interfaces:**
- Consumes: `Application.start_photo_chat(photo_ids, prompt)` and `answer_chat` from the chat plan; `CodexAnswer.generate_many` from Task 1.
- Produces: `photo_message(count: int) -> str` in `accessible_ai/chats.py` (`"Photo sent for AI analysis."` for 1, `"{count} photos sent for AI analysis."` otherwise); `MAX_CHAT_IMAGES = 8` in `accessible_ai/server.py`. `chat_send_photos {photo_ids}` now accepts 1 to 8 unique pending ids.

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_chats.py`:

```python
from accessible_ai.chats import photo_message

    def test_photo_message_counts_photos(self):
        self.assertEqual(photo_message(1), "Photo sent for AI analysis.")
        self.assertEqual(photo_message(3), "3 photos sent for AI analysis.")
```

(Place the test method inside `ChatStoreTests`.) Add to `ChatTests` in `tests/test_server.py`:

```python
    async def test_several_photos_become_one_chat_with_one_answer(self):
        self.provider.generate_many.return_value = "Combined answer"
        first, second = self.photos.add(image_bytes()), self.photos.add(image_bytes())
        async with connect(self.url) as ws:
            await ws.send(json.dumps({"type": "chat_send_photos",
                                      "photo_ids": [first["id"], second["id"]], "prompt": "Compare"}))
            chat_id = (await recv_until(ws, "chat_created"))["chat_id"]
            listing = await recv_until(ws, "chat_list", self.idle(chat_id))
        self.assertEqual(len(listing["chats"]), 1)
        chat = listing["chats"][0]
        self.assertEqual(chat["photo_ids"], [first["id"], second["id"]])
        self.assertEqual(chat["messages"][0]["content"], "Compare")
        self.assertEqual(chat["messages"][1]["content"], "Combined answer")
        images, prompt = self.provider.generate_many.await_args.args[:2]
        self.assertEqual(len(images), 2)
        self.assertEqual(prompt, "Compare")
        self.provider.generate.assert_not_called()
        for photo in (first, second):
            self.assertEqual(self.photos.get(photo["id"])["answer"], "Combined answer")

    async def test_default_message_counts_the_photos(self):
        photos = [self.photos.add(image_bytes()) for _ in range(3)]
        async with connect(self.url) as ws:
            await ws.send(json.dumps({"type": "chat_send_photos", "photo_ids": [p["id"] for p in photos]}))
            chat_id = (await recv_until(ws, "chat_created"))["chat_id"]
            listing = await recv_until(ws, "chat_list", self.idle(chat_id))
        self.assertEqual(listing["chats"][0]["messages"][0]["content"], "3 photos sent for AI analysis.")

    async def test_photo_list_is_validated(self):
        photos = [self.photos.add(image_bytes()) for _ in range(9)]
        async with connect(self.url) as ws:
            for ids, text in (([], "Choose"), ([photos[0]["id"]] * 2, "once"),
                              ([p["id"] for p in photos], "at most 8"), (["missing"], "not found")):
                await ws.send(json.dumps({"type": "chat_send_photos", "photo_ids": ids}))
                self.assertIn(text, (await recv_until(ws, "error"))["message"])
        self.assertTrue(all(self.photos.get(p["id"])["state"] == "Pending" for p in photos))

    async def test_failed_multi_photo_turn_returns_every_photo_to_pending(self):
        self.provider.generate_many.side_effect = RuntimeError("Codex failed")
        photos = [self.photos.add(image_bytes()) for _ in range(2)]
        async with connect(self.url) as ws:
            await ws.send(json.dumps({"type": "chat_send_photos", "photo_ids": [p["id"] for p in photos]}))
            await recv_until(ws, "chat_created")
            await recv_until(ws, "chat_list", lambda m: m["chats"] == [])
        self.assertEqual({self.photos.get(p["id"])["state"] for p in photos}, {"Pending"})

    async def test_follow_up_sends_every_image(self):
        self.provider.generate_many.return_value = "Combined"
        photos = [self.photos.add(image_bytes()) for _ in range(2)]
        async with connect(self.url) as ws:
            await ws.send(json.dumps({"type": "chat_send_photos", "photo_ids": [p["id"] for p in photos]}))
            chat_id = (await recv_until(ws, "chat_created"))["chat_id"]
            await recv_until(ws, "chat_list", self.idle(chat_id))
            await ws.send(json.dumps({"type": "chat_follow_up", "chat_id": chat_id, "text": "Which is bigger?"}))
            await asyncio.sleep(0.05)
            await recv_until(ws, "chat_list", lambda m: self.idle(chat_id)(m) and
                             len(m["chats"][0]["messages"]) == 4)
        self.assertEqual(len(self.provider.converse.await_args.args[0]), 2)
```

`self.provider` is an `AsyncMock`, so `generate_many` exists automatically; the single-photo tests from the chat plan keep passing because one id still calls `generate`.

- [ ] **Step 2: Run to see them fail**

Run: `python -m unittest tests.test_chats tests.test_server -v`
Expected: FAIL (`ImportError: photo_message`, and "Choose one photo" rejects two ids).

- [ ] **Step 3: Implement**

In `accessible_ai/chats.py` add:

```python
def photo_message(count):
    return PHOTO_MESSAGE if count == 1 else f"{count} photos sent for AI analysis."
```

In `accessible_ai/server.py`: add `MAX_CHAT_IMAGES = 8` beside `MAX_TEXT`, import `photo_message` instead of `PHOTO_MESSAGE`, and in `start_photo_chat` replace the id check and the first message:

```python
        if (not isinstance(photo_ids, list) or not photo_ids
                or not all(isinstance(item, str) for item in photo_ids)):
            raise ValueError("Choose at least one photo to send to AI.")
        if len(set(photo_ids)) != len(photo_ids):
            raise ValueError("Choose each photo once.")
        if len(photo_ids) > MAX_CHAT_IMAGES:
            raise ValueError(f"Send at most {MAX_CHAT_IMAGES} photos in one chat.")
```

```python
            self.chats.add_message(chat["id"], "user", prompt.strip() or photo_message(len(photo_ids)))
```

In `answer_chat`, replace the single-image `generate` branch:

```python
            if first_photo_turn:
                prompt = chat["prompt"] or self.prompt
                call = self.provider.generate if len(images) == 1 else self.provider.generate_many
                argument = images[0] if len(images) == 1 else images
                if knowledge.documents:
                    answer = await call(argument, prompt, knowledge)
                else:
                    answer = await call(argument, prompt)
```

and mark the share limitation next to the WhatsApp call:

```python
                # UNIMPLEMENTED(multi-image-share): the share page and WhatsApp message show only
                # the first photo of a multi-photo chat. Extend photos.shared / the /share page to a set.
```

- [ ] **Step 4: Run the tests**

Run: `python -m unittest discover -s tests -v`
Expected: PASS except the known `test_provisioning` error.

- [ ] **Step 5: Commit**

```bash
git add accessible_ai/chats.py accessible_ai/server.py tests/test_chats.py tests/test_server.py
git commit -m "Send several photos to AI as one chat"
```

---

### Task 3: ClearLens sends all collected photos as one chat

**Files:**
- Modify: `web-ui/lib/backend.ts`, `web-ui/components/AccessibleAiApp.tsx`, `web-ui/components/ChatDetailView.tsx`
- Modify: `tests/e2e_clearlens.py`, `README.md`, `AGENTS.md`

**Interfaces:**
- Consumes: `chat_send_photos {photo_ids: string[]}`; `ChatItem.images` (one entry per photo id, in order).
- Produces: `sendPhotoChat(photoIds: string[]): Promise<string>` replaces the single-id version and `sendPhotosToAi`.

- [ ] **Step 1: Write the failing browser check**

Add to `ClearLensTests` in `tests/e2e_clearlens.py`:

```python
    def test_two_collected_pictures_become_one_chat(self):
        self.page.set_input_files("input[aria-label='Upload multiple images']", [str(self.picture), str(self.picture)])
        self.page.get_by_role("button", name="Send 2 collected pictures to AI").click()
        expect(self.page.get_by_role("log").get_by_text("This is a demo response.")).to_be_visible(timeout=15000)
        expect(self.page.get_by_text("Photo 1 of 2")).to_be_visible()
        self.page.get_by_role("button", name="Next photo").click()
        expect(self.page.get_by_text("Photo 2 of 2")).to_be_visible()
        self.page.get_by_role("button", name="Back to all AI chats").click()
        expect(self.page.get_by_text("1 conversation").first).to_be_visible(timeout=10000)
```

Run: `python tests/e2e_clearlens.py`
Expected: the new test FAILS (two conversations appear, no "Photo 1 of 2").

- [ ] **Step 2: Implement the client**

In `web-ui/lib/backend.ts` change `sendPhotoChat` and delete `sendPhotosToAi` and its `waitFor`-based queue:

```ts
  const sendPhotoChat = useCallback(
    (photoIds: string[]) => requestChat({ type: 'chat_send_photos', photo_ids: photoIds }),
    [requestChat]
  );
```

Remove `sendPhotosToAi` from the returned object, add `sendPhotoChat`, and delete the `UNIMPLEMENTED(multi-image-chat)` comment block above the old function. Keep `waitFor` only if something else still uses it; otherwise delete it too.

In `AccessibleAiApp.tsx` replace `handleSendCollected`:

```tsx
  const handleSendCollected = async (photoIds: string[]) => {
    if (photoIds.length === 0 || isSending) return;
    setIsSending(true);
    try {
      const chatId = await backend.sendPhotoChat(photoIds);
      setSelectedChatId(chatId);
      setActiveView('chats');
      setMobileDetailOpen(true);
    } catch {
      // The server's message is already shown through backend.lastError on the camera screen.
    } finally {
      setIsSending(false);
    }
  };
```

Change `onSendCollected` in `CameraPreviewView.tsx`'s props type to `(photoIds: string[]) => void | Promise<void>` (it already passes an array). The `requestChat` rejection in `backend.ts` must also call `setLastError(error.message)` before rethrowing so the camera screen shows it: in the `'error'` case for a pending create waiter, call `setLastError(message.message)` as well as `waiter.reject(...)`.

`ChatDetailView.tsx` needs no change: the multi-image viewer ("Photo 1 of 2", Previous/Next, thumbnails) already exists in the design, and the chat-conversations plan (Task 6, Step 5) already fetches full-size images for every photo of a chat and marks every photo finished.

- [ ] **Step 3: Typecheck, build, run the check**

Run (in `web-ui/`): `npx tsc --noEmit && npm run build`, then from the repo root `python tests/e2e_clearlens.py`
Expected: all tests pass, including the new one, with no console errors.

- [ ] **Step 4: Docs and marker cleanup**

Remove "one answer for several images" from the unimplemented lists in `README.md` and `AGENTS.md`, and describe: "Send puts all collected pictures in one chat; the share link and WhatsApp message show only the first photo (`UNIMPLEMENTED(multi-image-share)`)." Run `grep -rn "UNIMPLEMENTED" web-ui accessible_ai --include=*.py --include=*.ts --include=*.tsx` and confirm `multi-image-chat` is gone and `multi-image-share` appears once in `server.py`.

- [ ] **Step 5: Full verification and commit**

Run: `python -m unittest discover -s tests -v`, `python tests/e2e_browser.py`, `python tests/e2e_clearlens.py`.

```bash
git add web-ui accessible_ai/web tests/e2e_clearlens.py README.md AGENTS.md
git commit -m "Send all collected pictures to AI as one chat"
```

---

## Self-Review

- **Spec coverage:** one conversation and one answer for several images is Tasks 1 to 3. Follow-ups over several images is covered by the Task 2 follow-up test and the provider's existing image replay. The gallery viewer already exists in the design, so Task 3 only supplies the data.
- **Placeholder scan:** no TBD steps. The two "copy the existing fixture shape" notes name the test file to copy from.
- **Type consistency:** `generate_many`, `photo_message`, `MAX_CHAT_IMAGES`, `sendPhotoChat(photoIds: string[])` and the `chat_send_photos` payload match across tasks and the chat-conversations plan.
- **Known limits (stated):** the share page and WhatsApp message show only the first photo, marked `UNIMPLEMENTED(multi-image-share)`. Eight images per chat is a product limit, not a CLI limit. Each follow-up re-sends every image, so many-image chats cost more per turn.
