# test/test_relationship_graph.py
# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 XZ Manj
"""core/relationship_graph.py の単体テスト（Qt 不要）。 実行: python -m unittest discover -s test -v"""

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import i18n
from core import relationship_graph as rg


def setUpModule():
    i18n.set_language("ja")


class FakeNode:
    def __init__(self, node_type, properties=None, children=None, name=""):
        self.node_type = node_type
        self.properties = properties if properties is not None else {}
        self.children = children or []
        self.spdx_id = self.properties.get("SPDXID", "")
        self.name = name or self.properties.get("name", "")
        self.parent = None


def P(name):
    return FakeNode("package", {"SPDXID": f"SPDXRef-{name}", "name": name, "versionInfo": "1.0"})


def R(a, b, typ="DEPENDS_ON", **extra):
    props = {"spdxElementId": f"SPDXRef-{a}", "relationshipType": typ, "relatedSpdxElement": f"SPDXRef-{b}"}
    props.update(extra)
    return FakeNode("relationship", props)


def make_root(pkgs, rels):
    return FakeNode("document", children=[
        FakeNode("document_info", {"name": "doc"}),
        FakeNode("packages_folder", children=[P(n) for n in pkgs]),
        FakeNode("relations_folder", children=[R(*r) if isinstance(r, tuple) else r for r in rels]),
    ])


def sid(n):
    return f"SPDXRef-{n}"


class BuildTest(unittest.TestCase):
    def test_tree_roots_children_and_dag(self):
        g = rg.build_graph(make_root("ABCD", [("A", "B"), ("A", "C"), ("B", "D"), ("C", "D")]))
        self.assertEqual(g.roots(), [sid("A")])
        self.assertEqual([l.child for l in g.children(sid("A"))], [sid("B"), sid("C")])
        self.assertEqual(len(g.parents(sid("D"))), 2)            # DAG: 複数の親
        self.assertEqual(g.orphans(), [])

    def test_orphan_and_roots(self):
        g = rg.build_graph(make_root("ABCE", [("A", "B"), ("C", "E", "CONTAINS")]))
        self.assertEqual(g.orphans(), [])                        # C, E は表示外の関係に登場 → 孤立ではない
        self.assertIn(sid("C"), g.roots())                       # 通常のルート候補
        g = rg.build_graph(make_root("ABZ", [("A", "B")]))
        self.assertEqual(g.orphans(), [sid("Z")])
        self.assertNotIn(sid("Z"), g.roots())

    def test_hidden_dangling_and_duplicates_are_kept_as_others(self):
        rels = [("A", "B"), ("A", "B"), ("A", "B", "DESCRIBES"), ("A", "NOPE"), ("SPDXRef-DOCUMENT", "A")]
        rels[-1] = FakeNode("relationship", {"spdxElementId": "SPDXRef-DOCUMENT", "relationshipType": "DEPENDS_ON",
                                             "relatedSpdxElement": sid("A")})
        g = rg.build_graph(make_root("AB", rels))
        self.assertEqual(len(g.links), 1)
        self.assertEqual(len(g.others), 4)                       # 重複1 + 型違い1 + dangling1 + DOCUMENT1

    def test_view_types_switch(self):
        root = make_root("ABC", [("A", "B"), ("B", "C", "CONTAINS")])
        self.assertEqual(len(rg.build_graph(root).links), 1)
        self.assertEqual(len(rg.build_graph(root, ("CONTAINS",)).links), 1)
        self.assertEqual(len(rg.build_graph(root, ("DEPENDS_ON", "CONTAINS")).links), 2)

    def test_duplicate_package_ids_and_no_id(self):
        root = make_root("AB", [])
        root.children[1].children.append(P("A"))
        root.children[1].children.append(FakeNode("package", {"name": "x"}))
        g = rg.build_graph(root)
        self.assertEqual((g.duplicate_ids, g.skipped_no_id, len(g.packages)), ([sid("A")], 1, 2))


class CycleTest(unittest.TestCase):
    def test_no_cycle(self):
        self.assertEqual(rg.find_cycles(rg.build_graph(make_root("ABC", [("A", "B"), ("B", "C")]))), [])

    def test_self_loop(self):
        g = rg.build_graph(make_root("AB", [("A", "A"), ("A", "B")]))
        self.assertEqual(rg.find_cycles(g), [[sid("A")]])

    def test_two_node_and_three_node(self):
        g = rg.build_graph(make_root("ABC", [("A", "B"), ("B", "C"), ("C", "A")]))
        self.assertEqual(rg.find_cycles(g), [[sid("A"), sid("B"), sid("C")]])
        self.assertEqual(rg.format_cycle(rg.find_cycles(g)[0]), f"{sid('A')} → {sid('B')} → {sid('C')} → {sid('A')}")

    def test_multiple_sccs_and_cyclic_links(self):
        g = rg.build_graph(make_root("ABCDEF", [("A", "B"), ("B", "A"), ("C", "D"), ("D", "E"), ("E", "C"), ("B", "F")]))
        cycles = rg.find_cycles(g)
        self.assertEqual(len(cycles), 2)
        self.assertEqual({tuple(sorted(c)) for c in cycles},
                         {tuple(sorted([sid("A"), sid("B")])), tuple(sorted([sid("C"), sid("D"), sid("E")]))})
        keys = rg.cyclic_link_keys(g)
        self.assertEqual(len(keys), 5)                           # B→F は循環に含まれない
        self.assertNotIn((sid("B"), "DEPENDS_ON", sid("F")), keys)

    def test_pure_cycle_is_still_reachable_from_roots(self):
        g = rg.build_graph(make_root("ABC", [("A", "B"), ("B", "A")]))
        self.assertEqual(g.roots(), [sid("A")])

    def test_would_create_cycle(self):
        g = rg.build_graph(make_root("ABCD", [("A", "B"), ("B", "C")]))
        self.assertIsNone(rg.would_create_cycle(g, sid("A"), sid("D")))
        self.assertIsNone(rg.would_create_cycle(g, sid("A"), sid("C")))      # 近道は循環ではない
        self.assertEqual(rg.would_create_cycle(g, sid("C"), sid("A")), [sid("C"), sid("A"), sid("B")])
        self.assertEqual(rg.would_create_cycle(g, sid("A"), sid("A")), [sid("A")])


class DisplayPathTest(unittest.TestCase):
    def test_paths(self):
        g = rg.build_graph(make_root("ABCDZ", [("A", "B"), ("B", "C"), ("A", "C"), ("D", "C")]))
        self.assertEqual(rg.find_display_path(g, sid("A")), [sid("A")])
        self.assertEqual(rg.find_display_path(g, sid("B")), [sid("A"), sid("B")])
        self.assertEqual(len(rg.find_display_path(g, sid("C"))), 2)          # A→C か D→C の短い方
        self.assertEqual(rg.find_display_path(g, sid("Z")), [rg.ORPHAN_KEY, sid("Z")])
        self.assertEqual(rg.find_display_path(g, "nope"), [])

    def test_cycle_only_component_is_reachable(self):
        g = rg.build_graph(make_root("ABC", [("A", "B"), ("B", "C"), ("C", "A")]))
        self.assertEqual(g.roots(), [sid("A")])
        self.assertEqual(rg.find_display_path(g, sid("C")), [sid("A"), sid("B"), sid("C")])


class CheckDropTest(unittest.TestCase):
    def setUp(self):
        self.g = rg.build_graph(make_root("ABCD", [("A", "B"), ("B", "C")]))

    def test_reasons(self):
        g = self.g
        self.assertTrue(rg.check_drop(g, sid("D"), sid("A"), "DEPENDS_ON").ok)
        self.assertEqual(rg.check_drop(g, sid("D"), sid("D"), "DEPENDS_ON").reason, "relview.err.self")
        self.assertEqual(rg.check_drop(g, sid("A"), sid("C"), "DEPENDS_ON").reason, "relview.err.cycle")   # 子孫の下へ
        self.assertEqual(rg.check_drop(g, sid("B"), sid("A"), "DEPENDS_ON").reason, "relview.err.duplicate")
        self.assertEqual(rg.check_drop(g, sid("D"), sid("A"), "CONTAINS").reason, "relview.err.type_not_in_view")
        self.assertEqual(rg.check_drop(g, sid("D"), "X", "DEPENDS_ON").reason, "relview.err.not_package")
        via = g.children(sid("A"))[0]
        self.assertEqual(rg.check_drop(g, sid("B"), sid("A"), "DEPENDS_ON", via, "move").reason,
                         "relview.err.same_parent")

    def test_reason_keys_exist_in_both_catalogs(self):
        i18n.reload_catalogs()
        for lang in ("ja", "en"):
            cat = i18n.catalog(lang)
            for k in rg.REASON_KEYS:
                self.assertIn(k, cat, f"{lang}: {k}")


class ScaleTest(unittest.TestCase):
    def test_deep_chain_no_recursion_error(self):
        n = 100_000
        pk = [FakeNode("package", {"SPDXID": f"p{i}", "name": "n"}) for i in range(n)]
        rl = [FakeNode("relationship", {"spdxElementId": f"p{i}", "relationshipType": "DEPENDS_ON",
                                        "relatedSpdxElement": f"p{i + 1}"}) for i in range(n - 1)]
        root = FakeNode("document", children=[FakeNode("packages_folder", children=pk),
                                              FakeNode("relations_folder", children=rl)])
        t0 = time.time()
        g = rg.build_graph(root)
        self.assertEqual(rg.find_cycles(g), [])
        self.assertEqual(len(g.roots()), 1)
        cyc = rg.would_create_cycle(g, f"p{n - 1}", "p0")
        self.assertEqual(len(cyc), n)
        rl.append(FakeNode("relationship", {"spdxElementId": f"p{n - 1}", "relationshipType": "DEPENDS_ON",
                                            "relatedSpdxElement": "p0"}))
        g = rg.build_graph(root)
        self.assertEqual(len(rg.find_cycles(g)[0]), n)
        self.assertLess(time.time() - t0, 30)

    def test_20000_packages_40000_links(self):
        n = 20_000
        pk = [FakeNode("package", {"SPDXID": f"p{i}", "name": "n"}) for i in range(n)]
        rl = []
        for i in range(1, n):
            for parent in (i // 2, (i * 7) % i):
                rl.append(FakeNode("relationship", {"spdxElementId": f"p{parent}", "relationshipType": "DEPENDS_ON",
                                                    "relatedSpdxElement": f"p{i}"}))
        root = FakeNode("document", children=[FakeNode("packages_folder", children=pk),
                                              FakeNode("relations_folder", children=rl)])
        t0 = time.time()
        g = rg.build_graph(root)
        self.assertEqual(rg.find_cycles(g), [])
        g.roots()
        g.orphans()
        self.assertLess(time.time() - t0, 10)


if __name__ == "__main__":
    unittest.main()
