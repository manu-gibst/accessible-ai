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
