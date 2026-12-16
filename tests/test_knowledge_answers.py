import unittest
from unittest.mock import AsyncMock

from accessible_ai.pipeline import CodexAnswer
from tests.test_knowledge_context import snapshot


class AnswerPathTests(unittest.IsolatedAsyncioTestCase):
    async def test_pipeline_attaches_slides_when_the_provider_takes_several_pictures(self):
        ask = AsyncMock(return_value='{"ids": ["D1-S2"], "query": ""}')
        ask_images = AsyncMock(return_value="Answer")
        result = await CodexAnswer().generate(b"photo", "Solve", snapshot(), ask=ask, ask_images=ask_images)
        self.assertEqual(result, "Answer")
        images, instruction = ask_images.await_args.args
        self.assertEqual(images, [b"photo", b"\xff\xd8slide2"])
        self.assertIn("slide 2", instruction)

    async def test_pipeline_without_ask_images_sends_text_only(self):
        ask = AsyncMock(side_effect=['{"ids": ["D1-S2"], "query": ""}', "Answer"])
        self.assertEqual(await CodexAnswer().generate(b"photo", "Solve", snapshot(), ask=ask), "Answer")
        self.assertNotIn("remaining attached pictures", ask.await_args.args[1])


import tempfile
from unittest.mock import Mock

from accessible_ai.packs import DeckEntry, PackError
from accessible_ai.photos import PhotoStore
from accessible_ai.server import Application
from accessible_ai.state import ResponseState
from tests.test_knowledge_context import knowledge_base
from tests.test_server import image_bytes


class CommitKnowledgeErrorTests(unittest.IsolatedAsyncioTestCase):
    async def sent_after(self, error):
        import json
        workspace = Application(ResponseState(), AsyncMock()).workspace("owner")
        upload, websocket = Mock(), AsyncMock()
        upload.commit = AsyncMock(side_effect=error)
        with self.assertLogs("accessible_ai.server", "WARNING") as logs:
            await workspace.commit_knowledge(upload, websocket)
        self.assertEqual(logs.output, [f"WARNING:accessible_ai.server:Knowledge upload refused: "
                                       f"{type(error).__name__}"])
        return json.loads(websocket.send.await_args.args[0])

    async def test_a_refused_pack_sends_its_message(self):
        message = "l9.pdf looks like lecture slides but has no records. Run /_build-knowledge-pack on the folder first."
        self.assertEqual(await self.sent_after(PackError(message)), {"type": "error", "message": message})

    async def test_an_unexpected_error_sends_a_fixed_message(self):
        self.assertEqual(await self.sent_after(OSError(r"C:\srv\users\owner\knowledge.json: disk full")),
                         {"type": "error",
                          "message": "The Knowledge Base could not be updated. Please try again."})


class FollowUpGenerationTests(unittest.IsolatedAsyncioTestCase):
    """Follow-ups reuse the first answer's slide ids only while the Knowledge Base is unchanged."""

    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app = Application(ResponseState(), AsyncMock())
        self.workspace = self.app.workspace("owner")
        self.workspace.photos = PhotoStore(self.tmp.name)
        self.workspace.knowledge = knowledge_base()
        self.chat = Mock()
        self.chat.ask = AsyncMock(return_value='{"ids": ["D1-S2"], "query": ""}')
        self.chat.answer = AsyncMock(return_value="First answer")
        self.chat.follow_up = AsyncMock(return_value="Second answer")
        self.image = image_bytes()
        self.photo_id = self.workspace.photos.add(self.image)["id"]

    async def first_answer(self):
        self.assertTrue(self.workspace.begin_request())
        await self.workspace.generate_gallery(self.photo_id, self.image, "Explain", chat=self.chat)
        self.assertEqual(self.workspace.photos.get(self.photo_id)["ai_status"], "done")

    async def follow_up(self):
        self.chat.ask.reset_mock()
        self.workspace.photos.begin_follow_up(self.photo_id, "Why?")
        self.assertTrue(self.workspace.begin_request())
        await self.workspace.generate_follow_up(self.photo_id, [self.image], "Why?", self.chat)
        return self.chat.follow_up.await_args.args[6]

    async def test_matching_generation_reuses_the_ids_without_selecting_again(self):
        await self.first_answer()
        item = self.workspace.photos.get(self.photo_id)
        self.assertEqual(item["knowledge_ids"], ["D1-S2"])
        self.assertEqual(item["knowledge_generation"], self.workspace.knowledge.snapshot.generation)
        self.assertTrue(item["knowledge_generation"])
        text = await self.follow_up()
        self.chat.ask.assert_not_awaited()
        self.assertIn("slide 2", text)

    async def test_re_upload_makes_the_follow_up_select_again(self):
        await self.first_answer()
        other = DeckEntry("Uni/l9.pdf", "Lecture 9: Graphs",
                          [{"title": "Graphs", "first": 1, "last": 2, "summary": ""}],
                          [{"slide": n, "title": f"Graphs {n}", "text": "", "visual": "", "equations": [],
                            "concepts": [], "synonyms": [], "questions": []} for n in (1, 2)], b"")
        self.workspace.knowledge.replace_extracted([], [other], [])
        self.chat.ask.return_value = '{"ids": [], "query": ""}'
        text = await self.follow_up()
        self.chat.ask.assert_awaited()  # selection ran again on the follow-up question
        self.assertNotIn("Graphs 2", text)  # the stale D1-S2 now names a different slide

    async def test_item_without_stored_ids_selects_on_the_follow_up(self):
        await self.first_answer()
        item = self.workspace.photos.get(self.photo_id)
        item.pop("knowledge_ids")
        item.pop("knowledge_generation", None)
        text = await self.follow_up()
        self.chat.ask.assert_awaited()
        self.assertIn("slide 2", text)
