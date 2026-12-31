import unittest
from unittest.mock import patch

from jobhawk import config, routing


class RoutingTests(unittest.TestCase):
    def test_ordered_subsets_and_pinned_boards(self):
        boards = ["lever:moon_01", "greenhouse:museum-north", "ashby:studio"]
        for providers in (["exa"], ["himalayas", "searxng"], ["boards"],
                          ["searxng", "exa", "himalayas", "boards"]):
            ids = boards.copy() if "boards" in providers else []
            order = providers.copy()
            routing.validate(order, ids)
            self.assertEqual(order, providers)
            self.assertEqual(ids, boards if "boards" in providers else [])
        routing.validate(["boards"], ["lever:" + "a" * 100])
        routing.validate(["boards"], [f"ashby:studio{i}" for i in range(6)])

    def test_invalid_provider_lists(self):
        for providers in (None, [], (), ("exa",), "exa", {"exa": True}, [False], [[]], ["exa", None],
                          ["exa", "exa"], ["EXA"], [" exa"], ["boards", "exa"], ["hunter"],
                          ["https://example.org"], ["exa"] * 5):
            with self.subTest(providers=providers), self.assertRaises(ValueError):
                routing.validate(providers, ["lever:moon"] if providers == ["boards", "exa"] else [])

    def test_invalid_board_lists(self):
        for ids in (None, [], (), ("lever:moon",), "lever:moon", [None], [[]], [False],
                    ["lever:moon"] * 2, [f"lever:moon{i}" for i in range(7)],
                    ["workday:moon"], ["Lever:moon"], ["lever:Moon"], ["lever:moon "],
                    ["ashby:moon\n"], ["lever:"], ["moon"], ["lever:moon:x"], ["lever:-moon"],
                    ["lever:../moon"], ["https://example.org"], ["ashby:" + "a" * 101]):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                routing.validate(["boards"], ids)
        for ids in (["ashby:moon"], None, (), ""):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                routing.validate(["himalayas"], ids)
        with patch.dict(config.ENDPOINTS, {"extra": ("example.org", "/{}")}), self.assertRaises(ValueError):
            routing.validate(["boards"], ["extra:moon"])
