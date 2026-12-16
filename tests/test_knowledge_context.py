import unittest
from unittest import mock
from unittest.mock import AsyncMock

from accessible_ai import knowledge as knowledge_module
from accessible_ai.knowledge import KnowledgeBase, knowledge_context
from accessible_ai.packs import DeckEntry, ReferenceEntry


def knowledge_base(documents=()):
    deck = DeckEntry("Uni/l4.pdf", "Lecture 4: Optimisation",
                     [{"title": "Gradient descent", "first": 1, "last": 3, "summary": "GD."}],
                     [{"slide": n, "title": f"Gradient descent {n}", "text": "Update rule", "visual": "Bowl",
                       "equations": [r"\eta"], "concepts": ["learning rate"], "synonyms": ["step size"],
                       "questions": []} for n in (1, 2, 3)], b"")
    reference = ReferenceEntry("Uni/fire.pdf", "Fire Safety Policy", "Fire rules.", [
        {"title": "Evacuation", "first_page": 11, "last_page": 13, "summary": "Leaving the building.",
         "keywords": ["evacuation"], "synonyms": ["fire drill"], "questions": [],
         "text": "Leave by the nearest exit.", "transcribed": False}])
    base = KnowledgeBase()
    slides = base.new_slides()
    slides.write("1-2.jpg", b"\xff\xd8slide2")
    base.replace_extracted(list(documents), [deck], [reference], slides)
    return base


def snapshot(documents=()):
    return knowledge_base(documents).snapshot


class ContextTests(unittest.IsolatedAsyncioTestCase):
    async def test_model_picks_slides_and_sections_from_the_catalog(self):
        ask = AsyncMock(return_value='{"ids": ["D1-S2", "R1-S1", "D9-S9"], "query": "exit"}')
        material = await knowledge_context(snapshot(), b"photo", "Explain", ask, attach_limit=2)
        catalog = ask.await_args.args[1]
        self.assertIn("[D1-S2] Gradient descent 2 | learning rate, step size", catalog)
        self.assertIn("[R1-S1] Evacuation (pages 11-13) | evacuation, fire drill", catalog)
        self.assertEqual(material.ids, ["D1-S2", "R1-S1"])
        self.assertIn("(Lecture 4: Optimisation, slide 2)", material.text)
        self.assertIn("(Fire Safety Policy, pages 11-13)", material.text)
        self.assertIn("Leave by the nearest exit.", material.text)
        self.assertEqual(material.pictures, [b"\xff\xd8slide2"])

    async def test_follow_up_reuses_chosen_ids_without_asking(self):
        ask = AsyncMock()
        material = await knowledge_context(snapshot(), b"photo", "And why?", ask, chosen=["R1-S1"])
        ask.assert_not_awaited()
        self.assertIn("Evacuation", material.text)

    async def test_unreadable_reply_falls_back_to_keywords(self):
        ask = AsyncMock(return_value="the fire drill section")
        material = await knowledge_context(snapshot(), b"photo", "", ask)
        self.assertIn("R1-S1", material.ids)

    async def test_deeply_nested_reply_falls_back_to_keywords(self):
        depth = 200_000
        ask = AsyncMock(return_value='{"ids": ' + "[" * depth + "]" * depth + '} the fire drill section')
        material = await knowledge_context(snapshot(), b"photo", "", ask)
        self.assertIn("R1-S1", material.ids)

    async def test_large_catalog_narrows_to_topics_and_documents_first(self):
        ask = AsyncMock(side_effect=['{"topics": ["R1"]}', '{"ids": ["R1-S1"], "query": ""}'])
        with mock.patch.object(knowledge_module, "CATALOG_LIMIT", 40):
            material = await knowledge_context(snapshot(), b"photo", "", ask)
        self.assertIn("[R1] Fire Safety Policy", ask.await_args_list[0].args[1])
        self.assertEqual(material.ids, ["R1-S1"])

    async def test_nothing_relevant_says_so(self):
        ask = AsyncMock(return_value='{"ids": [], "query": ""}')
        material = await knowledge_context(snapshot(), b"photo", "", ask)
        self.assertIn("No relevant material", material.text)
        self.assertEqual((material.pictures, material.ids), ([], []))

    async def test_plain_documents_are_searched_with_the_selection_query(self):
        documents = [("notes.md", "Momentum keeps a velocity. " * 600), ("x.md", "Treaty history. " * 600)]
        ask = AsyncMock(return_value='{"ids": [], "query": "momentum velocity"}')
        material = await knowledge_context(snapshot(documents), b"photo", "", ask)
        self.assertIn("notes.md", material.text)
        self.assertNotIn("x.md", material.text)
