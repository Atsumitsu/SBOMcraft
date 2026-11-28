# test/test_relationship_edit.py
# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 XZ Manj
"""core/relationship_edit.py の単体テスト（Qt 不要）。 実行: python -m unittest discover -s test -v"""

import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core import i18n
from core import relationship_edit as re_
from core import relationship_graph as rg
from core.serializer import build_spdx_document
from test_relationship_graph import FakeNode, R, make_root, sid


def setUpModule():
    i18n.set_language("ja")


def make_node(*, name, node_type, spdx_id, properties):
    return FakeNode(node_type, properties, name=name)


def rel_props(root):
    return [n.properties for f in root.children for n in f.children if n.node_type == "relationship"]


def triples(root):
    return sorted((p["spdxElementId"], p["relationshipType"], p["relatedSpdxElement"]) for p in rel_props(root))


class Base(unittest.TestCase):
    def setUp(self):
        # A→B→C, A→D、E は孤立、表示外: A -CONTAINS-> E は無し（E を孤立のまま）
        self.rels = [R("A", "B"), R("B", "C", comment="keep me"), R("A", "D"), R("A", "B", "DESCRIBES", comment="hidden")]
        self.root = make_root("ABCDE", self.rels)
        self.g = rg.build_graph(self.root)
        self.s = re_.EditSession(self.g)

    def link(self, a, b):
        return self.g.links[(sid(a), "DEPENDS_ON", sid(b))]


class OperationsTest(Base):
    def test_move_keeps_node_and_comment(self):
        via = self.link("B", "C")
        chk = self.s.drop(sid("C"), sid("A"), "move", via)
        self.assertTrue(chk.ok)
        self.assertNotIn((sid("B"), "DEPENDS_ON", sid("C")), self.g.links)
        moved = self.g.links[(sid("A"), "DEPENDS_ON", sid("C"))]
        self.assertIs(moved.node, via.node)
        plan = self.s.build_plan()
        self.assertEqual((len(plan.added), len(plan.removed), len(plan.modified)), (0, 0, 1))

    def test_copy_adds_new_link_and_keeps_old(self):
        self.assertTrue(self.s.drop(sid("C"), sid("A"), "copy", self.link("B", "C")).ok)
        self.assertEqual(len(self.g.parents(sid("C"))), 2)
        plan = self.s.build_plan()
        self.assertEqual((len(plan.added), len(plan.removed), len(plan.modified)), (1, 0, 0))

    def test_orphan_gets_linked_with_new_type(self):
        self.assertIn(sid("E"), self.g.orphans())
        self.assertTrue(self.s.drop(sid("E"), sid("D"), "move", None, "DEPENDS_ON").ok)
        self.assertEqual(self.g.orphans(), [])

    def test_move_to_root_and_detach_orphan(self):
        # C は B→C だけが唯一の関係。外すとどの関係にも登場しなくなるので孤立グループへ移る
        self.assertTrue(self.s.drop(sid("C"), None, "move", self.link("B", "C")).ok)
        self.assertIn(sid("C"), self.g.orphans())
        self.assertNotIn(sid("C"), self.g.roots())
        self.assertEqual(self.s.drop(sid("A"), None, "move", None).reason, "relview.err.already_root")
        self.assertEqual(self.s.drop(sid("C"), None, "copy", None).reason, "relview.err.copy_to_root")
        # 孤立グループへのドロップ = 親リンクをすべて外す
        self.assertEqual(self.s.remove_parent_links(sid("D")), 1)
        self.assertEqual(self.g.orphans(), [sid("C"), sid("D"), sid("E")])

    def test_removing_parent_keeps_root_when_other_links_remain(self):
        # B は子 C を持つので、親 A とのリンクを外しても最上位に残る（孤立にはならない）
        self.assertTrue(self.s.drop(sid("B"), None, "move", self.link("A", "B")).ok)
        self.assertIn(sid("B"), self.g.roots())
        self.assertNotIn(sid("B"), self.g.orphans())

    def test_cycle_rejected_and_nothing_changes(self):
        chk = self.s.drop(sid("A"), sid("C"), "move", None)
        self.assertFalse(chk.ok)
        self.assertEqual(chk.reason, "relview.err.cycle")
        self.assertEqual(chk.cycle, [sid("C"), sid("A"), sid("B")])
        self.assertFalse(self.s.dirty)

    def test_duplicate_rejected(self):
        self.assertEqual(self.s.drop(sid("C"), sid("B"), "copy", self.link("B", "C")).reason, "relview.err.duplicate")

    def test_change_type(self):
        g = rg.build_graph(self.root, ("DEPENDS_ON", "CONTAINS"))
        s = re_.EditSession(g)
        via = g.links[(sid("B"), "DEPENDS_ON", sid("C"))]
        self.assertTrue(s.change_type(via, "CONTAINS").ok)
        plan = s.build_plan()
        self.assertEqual(len(plan.modified), 1)
        res = re_.apply_plan(self.root, plan, make_node)
        self.assertEqual(res.modified[0].properties["relationshipType"], "CONTAINS")
        self.assertEqual(res.modified[0].properties["comment"], "keep me")
        self.assertEqual(self.s.change_type(via, "CONTAINS").reason, "relview.err.type_not_in_view")

    def test_remove_link_and_remove_all(self):
        self.assertEqual(self.s.remove_all_links(sid("B")), 2)
        self.assertEqual(len(self.g.links), 1)
        self.assertTrue(self.s.undo())
        self.assertEqual(len(self.g.links), 3)

    def test_undo_redo_and_group(self):
        before = dict(self.g.links)
        with self.s.group():
            self.s.drop(sid("C"), sid("A"), "move", self.link("B", "C"))
            self.s.drop(sid("E"), sid("A"), "move", None)
            self.s.remove_link(self.link("A", "D"))
        self.assertTrue(self.s.dirty)
        self.assertTrue(self.s.undo())
        self.assertEqual(self.g.links, before)
        self.assertFalse(self.s.can_undo)
        self.assertTrue(self.s.redo())
        self.assertNotIn((sid("A"), "DEPENDS_ON", sid("D")), self.g.links)
        self.assertIn((sid("A"), "DEPENDS_ON", sid("E")), self.g.links)
        self.s.undo()
        self.s.drop(sid("E"), sid("A"), "move", None)
        self.assertFalse(self.s.can_redo)                                # 新しい操作で redo は破棄

    def test_add_then_remove_in_group_undo_is_exact(self):
        before = dict(self.g.links)
        with self.s.group():
            self.s.add_link(sid("A"), sid("E"), "DEPENDS_ON")
            self.s.remove_link(self.g.links[(sid("A"), "DEPENDS_ON", sid("E"))])
        self.s.undo()
        self.assertEqual(self.g.links, before)

    def test_undo_back_to_base_gives_empty_plan(self):
        self.s.drop(sid("C"), sid("A"), "move", self.link("B", "C"))
        self.s.undo()
        self.assertTrue(self.s.build_plan().is_empty)


class ApplyTest(Base):
    def test_hidden_relationships_untouched_and_saved_json_reflects(self):
        hidden_before = copy.deepcopy(self.rels[3].properties)
        self.s.drop(sid("C"), sid("A"), "move", self.link("B", "C"))      # 変更
        self.s.drop(sid("E"), sid("D"), "move", None)                     # 追加
        self.s.remove_link(self.link("A", "B"))                           # 削除
        res = re_.apply_plan(self.root, self.s.build_plan(), make_node)
        self.assertEqual((len(res.added), len(res.removed), len(res.modified)), (1, 1, 1))
        self.assertEqual(self.rels[3].properties, hidden_before)
        self.assertEqual(triples(self.root), sorted([
            (sid("A"), "DEPENDS_ON", sid("C")), (sid("A"), "DEPENDS_ON", sid("D")),
            (sid("D"), "DEPENDS_ON", sid("E")), (sid("A"), "DESCRIBES", sid("B"))]))
        doc = build_spdx_document(self.root)
        self.assertEqual(len(doc["relationships"]), 4)
        moved = next(r for r in doc["relationships"] if r["relatedSpdxElement"] == sid("C"))
        self.assertEqual(moved["comment"], "keep me")
        node = res.modified[0]
        self.assertEqual(node.name, f"🔗 {sid('A')} ➔ [DEPENDS_ON] ➔ {sid('C')}")
        self.assertEqual(node.spdx_id, f"{sid('A')}-{sid('C')}")

    def test_rebuild_after_apply_is_clean(self):
        self.s.drop(sid("C"), sid("A"), "copy", self.link("B", "C"))
        re_.apply_plan(self.root, self.s.build_plan(), make_node)
        s2 = re_.EditSession(rg.build_graph(self.root))
        self.assertTrue(s2.build_plan().is_empty)
        self.assertFalse(s2.dirty)
        self.assertEqual(len(s2.graph.parents(sid("C"))), 2)

    def test_creates_relations_folder_after_packages(self):
        root = make_root("AB", [])
        root.children.pop()                                                # relations_folder なし
        s = re_.EditSession(rg.build_graph(root))
        s.add_link(sid("A"), sid("B"), "DEPENDS_ON")
        res = re_.apply_plan(root, s.build_plan(), make_node)
        self.assertTrue(res.created_folder)
        self.assertEqual([c.node_type for c in root.children], ["document_info", "packages_folder", "relations_folder"])
        self.assertEqual(len(root.children[2].children), 1)

    def test_stale_nodes_are_skipped(self):
        self.s.drop(sid("C"), sid("A"), "move", self.link("B", "C"))
        self.s.remove_link(self.link("A", "D"))
        self.rels[1].properties["relatedSpdxElement"] = sid("E")           # 計画後に別経路で変更された
        self.rels[2].properties["relationshipType"] = "OTHER"
        res = re_.apply_plan(self.root, self.s.build_plan(), make_node)
        self.assertEqual(len(res.skipped), 2)
        self.assertFalse(res.changed)


if __name__ == "__main__":
    unittest.main()
