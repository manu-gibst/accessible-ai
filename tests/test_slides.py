import asyncio
import base64
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock
from unittest.mock import AsyncMock

from PIL import Image, ImageDraw
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from accessible_ai import knowledge as knowledge_module
from accessible_ai.knowledge import KnowledgeBase, KnowledgeUpload, knowledge_context
from accessible_ai.pipeline import CodexAnswer
from accessible_ai.server import Application
from accessible_ai.slides import Page, index_deck, is_slide_deck, keep_pages, render_pages
from accessible_ai.state import ResponseState


def slide_pdf(count=3, size=(1600, 900)):
    """An image-only PDF whose pages look like slides: each has a different drawing."""
    pages = []
    for number in range(count):
        page = Image.new("RGB", size, "white")
        ImageDraw.Draw(page).rectangle((100 + 150 * number, 200, 400 + 150 * number, 600), fill="navy")
        pages.append(page)
    output = BytesIO()
    pages[0].save(output, format="PDF", save_all=True, append_images=pages[1:])
    return output.getvalue()


def jpeg(color="white", drawing=False):
    image = Image.new("RGB", (320, 180), color)
    if drawing:
        ImageDraw.Draw(image).ellipse((40, 40, 200, 160), fill="red")
    output = BytesIO()
    image.save(output, format="JPEG")
    return output.getvalue()


def describe_reply(numbers, skip=()):
    return json.dumps([{
        "slide": number, "skip": number in skip, "title": f"Gradient descent part {number}",
        "text": "Update rule and learning rate", "equations": [r"\theta_{t+1} = \theta_t - \eta \nabla L"],
        "visual": "Bowl-shaped loss surface with steps descending to the minimum.",
        "concepts": ["gradient descent", "learning rate"], "synonyms": ["step size", "GD"],
        "questions": ["What happens if the learning rate is too large?"],
    } for number in numbers])


def fake_describer(skip=()):
    """Answers slide batches with records, and the topic request with one topic."""
    async def describe(images, prompt):
        if not images:
            return json.dumps({"lecture": "Lecture 4: Optimisation", "topics": [
                {"title": "Gradient descent", "first": 1, "last": 99, "summary": "Update rule."}]})
        numbers = [int(part) for part in prompt.split("in order: slides ")[1].split("\n")[0].rstrip(".").split(", ")]
        return describe_reply(numbers, skip)
    return AsyncMock(side_effect=describe)


def deck(name="optimisation.pdf", count=3):
    slides = [{"slide": number, "title": f"Gradient descent part {number}", "text": "Update rule",
               "equations": [r"\eta"], "visual": "Loss surface", "concepts": ["gradient descent"],
               "synonyms": ["step size"], "questions": [], "image": jpeg(drawing=True)}
              for number in range(1, count + 1)]
    from accessible_ai.slides import Deck
    return Deck(name, "Lecture 4: Optimisation",
                [{"title": "Gradient descent", "first": 1, "last": count, "summary": "Update rule."}], slides)


class DeckDetectionTests(unittest.TestCase):
    def test_landscape_pdf_is_a_slide_deck_and_portrait_is_not(self):
        self.assertTrue(is_slide_deck(slide_pdf()))
        self.assertFalse(is_slide_deck(slide_pdf(size=(900, 1270))))
        self.assertFalse(is_slide_deck(b"not a pdf"))

    def test_pages_render_to_jpeg(self):
        images = render_pages(slide_pdf(2))
        self.assertEqual(len(images), 2)
        with Image.open(BytesIO(images[0])) as picture:
            self.assertEqual(picture.format, "JPEG")
            self.assertGreater(picture.width, picture.height)


class KeepPagesTests(unittest.TestCase):
    def test_blank_pages_and_animation_builds_are_dropped(self):
        pages = [
            Page(1, "Gradient descent\n- update rule", jpeg(drawing=True)),
            Page(2, "Gradient descent\n- update rule\n- learning rate", jpeg(drawing=True)),
            Page(3, "", jpeg()),  # blank
            Page(4, "Momentum\n- velocity", jpeg(drawing=True)),
            Page(5, "", jpeg(drawing=True)),  # picture only, different from the next
            Page(6, "", jpeg("black")),
        ]
        self.assertEqual([page.number for page in keep_pages(pages)], [2, 4, 5])

    def test_identical_text_and_picture_keep_only_the_last_copy(self):
        pages = [Page(1, "Summary", jpeg(drawing=True)), Page(2, "Summary", jpeg(drawing=True))]
        self.assertEqual([page.number for page in keep_pages(pages)], [2])


class IndexDeckTests(unittest.IsolatedAsyncioTestCase):
    async def test_slides_are_described_skipped_and_grouped(self):
        describe = fake_describer(skip={1})
        progress = AsyncMock()
        result = await index_deck(describe, "lecture4.pdf", slide_pdf(3), progress)
        self.assertEqual(result.title, "Lecture 4: Optimisation")
        self.assertEqual([slide["slide"] for slide in result.slides], [2, 3])
        self.assertEqual(result.slides[0]["equations"], [r"\theta_{t+1} = \theta_t - \eta \nabla L"])
        self.assertTrue(result.slides[0]["image"].startswith(b"\xff\xd8"))
        self.assertEqual(result.topics[0]["title"], "Gradient descent")
        progress.assert_awaited_with(3, 3)
        batch_images = describe.await_args_list[0].args[0]
        self.assertEqual(len(batch_images), 3)

    async def test_unreadable_model_reply_keeps_slides_with_extracted_text_only(self):
        describe = AsyncMock(return_value="This is a demo response.")
        with mock.patch("accessible_ai.slides.page_texts", return_value=["Intro\nhello", "", "Topic B"]):
            result = await index_deck(describe, "deck.pdf", slide_pdf(3))
        self.assertEqual([slide["title"] for slide in result.slides], ["Intro", "Topic B"])
        self.assertEqual(result.title, "deck.pdf")
        self.assertEqual(result.topics[0]["first"], 1)


class StoreTests(unittest.IsolatedAsyncioTestCase):
    async def upload(self, base, describe, name="lecture4.pdf"):
        upload = KnowledgeUpload()
        upload.begin_file(name)
        upload.append(base64.b64encode(slide_pdf(2)).decode())
        upload.finish_file()
        progress = AsyncMock()
        return await upload.commit(base, describe, progress), progress

    async def test_deck_upload_saves_pictures_reloads_and_clears(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "knowledge.json"
            base = KnowledgeBase(path)
            status, progress = await self.upload(base, fake_describer())
            self.assertEqual(status["documents"], ["lecture4.pdf"])
            self.assertEqual(status["slides"], 2)
            message = progress.await_args.args[0]
            self.assertEqual((message["type"], message["done"], message["total"]), ("knowledge_progress", 2, 2))
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["version"], 2)
            self.assertIsInstance(saved["decks"][0]["slides"][0]["image"], str)

            reloaded = KnowledgeBase(path).snapshot
            deck_data, record = reloaded.slides()["D1-S1"]
            self.assertTrue(reloaded.slide_image(deck_data, record).startswith(b"\xff\xd8"))
            first_folder = Path(directory) / "knowledge-slides" / deck_data["folder"]
            self.assertTrue(first_folder.is_dir())

            await self.upload(base, fake_describer(), "lecture5.pdf")
            self.assertFalse(first_folder.exists())  # a replacement removes the old pictures
            base.clear()
            self.assertFalse(path.exists())
            self.assertEqual(list((Path(directory) / "knowledge-slides").iterdir()), [])

    async def test_deck_without_describer_is_refused_and_portrait_pdf_stays_text(self):
        with self.assertRaisesRegex(ValueError, "OPENROUTER_API_KEY"):
            await self.upload(KnowledgeBase(), None)
        upload = KnowledgeUpload()
        upload.begin_file("scan.pdf")
        upload.append(base64.b64encode(slide_pdf(1, size=(900, 1270))).decode())
        with self.assertRaisesRegex(ValueError, "no selectable text"):
            upload.finish_file()

    def test_version_one_file_still_loads(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "knowledge.json"
            path.write_text(json.dumps({"version": 1, "documents": [["a.md", "Hello there"]]}), encoding="utf-8")
            self.assertEqual(KnowledgeBase(path).status()["documents"], ["a.md"])


class ContextTests(unittest.IsolatedAsyncioTestCase):
    def snapshot(self, count=3, documents=()):
        base = KnowledgeBase()
        base.replace_extracted(list(documents), [deck(count=count)])
        return base.snapshot

    async def test_model_picks_slides_and_their_pictures_are_returned(self):
        ask = AsyncMock(return_value='```json\n{"slides": ["D1-S2", "D9-S9", "D1-S2"], "query": "learning rate"}\n```')
        text, pictures = await knowledge_context(self.snapshot(), b"photo", "Explain", ask, attach_limit=1)
        catalog_prompt = ask.await_args.args[1]
        self.assertIn("[D1-S1] Gradient descent part 1 | gradient descent, step size", catalog_prompt)
        self.assertIn("Slide D1-S2: Lecture 4: Optimisation (optimisation.pdf), slide 2", text)
        self.assertNotIn("D9-S9", text)
        self.assertIn("$\\eta$", text)
        self.assertIn("in this order: D1-S2", text)
        self.assertEqual(len(pictures), 1)

    async def test_unreadable_selection_falls_back_to_keywords(self):
        ask = AsyncMock(return_value="I think gradient descent part 3 is relevant")
        text, pictures = await knowledge_context(self.snapshot(), b"photo", "", ask)
        self.assertIn("Slide D1-S", text)
        self.assertEqual(pictures, [])

    async def test_no_relevant_slides_says_so(self):
        ask = AsyncMock(return_value='{"slides": [], "query": ""}')
        text, _ = await knowledge_context(self.snapshot(), b"photo", "", ask)
        self.assertIn("No relevant excerpts", text)

    async def test_large_catalog_narrows_to_topics_first(self):
        ask = AsyncMock(side_effect=['{"topics": ["D1-T1"]}', '{"slides": ["D1-S1"], "query": "gd"}'])
        with mock.patch.object(knowledge_module, "CATALOG_LIMIT", 50):
            text, _ = await knowledge_context(self.snapshot(), b"photo", "", ask)
        self.assertEqual(ask.await_count, 2)
        self.assertIn("[D1-T1] Lecture 4: Optimisation - Gradient descent", ask.await_args_list[0].args[1])
        self.assertIn("slide 1", text)

    async def test_text_documents_are_searched_with_the_selection_query(self):
        documents = [("notes.md", "Momentum keeps a velocity term. " * 500),
                     ("other.md", "Unrelated history of the treaty. " * 500)]
        ask = AsyncMock(return_value='{"slides": [], "query": "momentum velocity"}')
        text, _ = await knowledge_context(self.snapshot(documents=documents), b"photo", "", ask)
        self.assertIn("notes.md", text)
        self.assertNotIn("other.md", text)


class AnswerTests(unittest.IsolatedAsyncioTestCase):
    async def test_answer_attaches_chosen_slides_when_provider_takes_several_pictures(self):
        base = KnowledgeBase()
        base.replace_extracted([], [deck()])
        ask = AsyncMock(return_value='{"slides": ["D1-S3"], "query": "x"}')
        ask_images = AsyncMock(return_value="The answer")
        answer = await CodexAnswer().generate(b"photo", "Solve", base.snapshot, ask=ask, ask_images=ask_images)
        self.assertEqual(answer, "The answer")
        images, instruction = ask_images.await_args.args
        self.assertEqual(images[0], b"photo")
        self.assertEqual(len(images), 2)
        self.assertIn("cite it as (lecture title, slide number)", instruction)

    async def test_single_picture_provider_gets_descriptions_only(self):
        base = KnowledgeBase()
        base.replace_extracted([], [deck()])
        ask = AsyncMock(side_effect=['{"slides": ["D1-S3"], "query": "x"}', "The answer"])
        self.assertEqual(await CodexAnswer().generate(b"photo", "Solve", base.snapshot, ask=ask), "The answer")
        self.assertIn("slide 3 - Gradient descent part 3", ask.await_args.args[1])
        self.assertNotIn("attached pictures", ask.await_args.args[1])


class UploadOverWebSocketTests(unittest.IsolatedAsyncioTestCase):
    async def test_slide_upload_reports_progress_then_status(self):
        describer = type("Describer", (), {"available": True})()
        describer.ask_images = fake_describer()
        app = Application(ResponseState(), AsyncMock(), knowledge=KnowledgeBase(), describer=describer)
        server = await serve(app.connection, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        try:
            async with connect(f"ws://127.0.0.1:{port}/ws?preview=1") as websocket:
                await websocket.recv()
                await websocket.recv()  # camera_state
                messages = [{"type": "knowledge_begin"}, {"type": "knowledge_file_begin", "name": "l4.pdf"},
                            {"type": "knowledge_chunk", "data": base64.b64encode(slide_pdf(2)).decode()},
                            {"type": "knowledge_file_end"}]
                for message in messages:
                    await websocket.send(json.dumps(message))
                    self.assertEqual(json.loads(await websocket.recv())["type"], "knowledge_ack")
                await websocket.send(json.dumps({"type": "knowledge_commit"}))
                progress = json.loads(await asyncio.wait_for(websocket.recv(), 10))
                self.assertEqual(progress["type"], "knowledge_progress")
                status = json.loads(await asyncio.wait_for(websocket.recv(), 10))
                self.assertEqual((status["type"], status["slides"]), ("knowledge_status", 2))
        finally:
            server.close()
            await server.wait_closed()

    async def test_slide_upload_without_openrouter_key_reports_an_error(self):
        describer = type("Describer", (), {"available": False})()
        app = Application(ResponseState(), AsyncMock(), knowledge=KnowledgeBase(), describer=describer)
        upload = KnowledgeUpload()
        upload.begin_file("l4.pdf")
        upload.append(base64.b64encode(slide_pdf(1)).decode())
        upload.finish_file()
        websocket = AsyncMock()
        await app.commit_knowledge(upload, websocket)
        message = json.loads(websocket.send.await_args.args[0])
        self.assertEqual(message["type"], "error")
        self.assertIn("OPENROUTER_API_KEY", message["message"])


if __name__ == "__main__":
    unittest.main()
