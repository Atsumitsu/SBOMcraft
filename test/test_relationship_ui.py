# test/test_relationship_ui.py
# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 XZ Manj
"""
Relationship 編集ウィンドウ（ui/relationship_dialog.py）の自動テスト。

画面を出さずに動かす（QT_QPA_PLATFORM=offscreen）。PySide6 が無い環境では、全体を skip する。
実行: python -m unittest discover -s test -p "test_relationship_ui.py" -v

* QAbstractItemModelTester: 自作モデルの index / parent / rowCount / fetchMore の不整合を検査する。
  不整合は qWarning に出る（"FAIL!" を含むメッセージ）。ModelTest が集めて、1 件でもあれば失敗にする。
* 実際のマウスドラッグは自動化しない。ドラッグ中の判定とドロップは RelTreeView.drag_move / drop_onto で直接呼ぶ。
* 確認ダイアログ（QMessageBox）は差し替える。
"""

import os
import sys
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":
    # Windows の offscreen は、Qt 同梱のフォントフォルダを探して警告を出す（Qt はフォントを同梱しない）。
    # QApplication を作る前に、OS のフォントフォルダを教えておく。
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts"))

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from PySide6.QtCore import QItemSelectionModel, Qt, qInstallMessageHandler
    from PySide6.QtTest import QAbstractItemModelTester, QTest
    from PySide6.QtWidgets import QApplication, QMessageBox
    HAVE_QT = True
except ImportError:                                           # pragma: no cover
    HAVE_QT = False

from core import i18n
from core import relationship_graph as rg
from core.relationship_edit import apply_plan
from test_relationship_edit import make_node, triples
from test_relationship_graph import FakeNode, R, make_root, sid

if HAVE_QT:
    from ui import theme
    from ui.relationship_dialog import COL_STATE, RelationshipDialog, RelTreeModel

_app = None


def setUpModule():
    global _app
    if not HAVE_QT:
        raise unittest.SkipTest("PySide6 が無いため、UI テストを skip します")
    _app = QApplication.instance() or QApplication([])
    i18n.set_language("ja")
    theme.apply_theme(_app, "light")


def tearDownModule():
    i18n.set_language("ja")


YES = QMessageBox.StandardButton.Yes if HAVE_QT else None
NO = QMessageBox.StandardButton.No if HAVE_QT else None


def pump():
    QApplication.processEvents()


# ---------------------------------------------------------------------------
# 共通
# ---------------------------------------------------------------------------

class DialogBase(unittest.TestCase):
    """A→B→C, A→D, E は孤立。表示外: A -DESCRIBES-> B"""

    PKGS = "ABCDE"
    RELS = [("A", "B"), ("B", "C"), ("A", "D"), ("A", "B", "DESCRIBES")]

    def setUp(self):
        self.make(self.PKGS, self.RELS)

    def make(self, pkgs, rels):
        self.root = make_root(pkgs, rels)
        self.jumped = []
        self.dlg = RelationshipDialog(
            root_getter=lambda: self.root,
            apply_callback=self._apply_cb,
            jump_callback=lambda n: (self.jumped.append(n), True)[1],
        )
        self.addCleanup(self._close, self.dlg)
        self.model = self.dlg._model
        self.sess = lambda: self.dlg._session

    def _apply_cb(self, plan):
        return apply_plan(self.root, plan, make_node)

    @staticmethod
    def _close(dlg):
        try:
            dlg.force_close()
            dlg.deleteLater()
        except RuntimeError:                                      # すでに閉じて破棄されている
            pass

    # -- ヘルパー -----------------------------------------------------------------

    def node(self, *path):
        """名前（A, B ...）の並びでノードを取る。孤立グループは "ORPHAN"。"""
        keys = [rg.ORPHAN_KEY if p == "ORPHAN" else sid(p) for p in path]
        idx = self.model.find_path(keys)
        self.assertTrue(idx.isValid(), f"ツリーに無い: {path}")
        return self.model.node_of(idx)

    def links(self):
        return set(self.sess().graph.links)

    @staticmethod
    def key(a, b, typ="DEPENDS_ON"):
        return (sid(a), typ, sid(b))

    def select(self, *nodes):
        sm = self.dlg.tree.selectionModel()
        sm.clearSelection()
        for n in nodes:
            sm.select(self.model.index_of(n),
                      QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)


def expand_all(model, limit=20000):
    """遅延展開されるノードをすべて読み込む（循環ノードで止まるので有限）。"""
    stack = [model.index(r, 0) for r in range(model.rowCount())]
    n = 0
    while stack and n < limit:
        idx = stack.pop()
        n += 1
        if model.canFetchMore(idx):
            model.fetchMore(idx)
        stack.extend(model.index(r, 0, idx) for r in range(model.rowCount(idx)))
    return n


# ---------------------------------------------------------------------------
# 1. モデル
# ---------------------------------------------------------------------------

class ModelTest(unittest.TestCase):
    """QAbstractItemModelTester は、不整合を qWarning に出す（Fatal だとプロセスごと止まり、他のテストが走らない）。
    出たメッセージを集めて、tearDown で 1 件でもあれば失敗にする。

    検査器は fetchMore を modelReset の処理中に同期で呼び、その行挿入を「変更の割り込み」と報告する。
    実際のビューはそうしないので、検査器には全ノードを先に作った状態（eager）を見せ、
    遅延展開（fetchMore）は検査器なしで、行挿入の通知を直接確認する。"""

    def setUp(self):
        self._messages = []
        self._prev_handler = qInstallMessageHandler(lambda mode, ctx, msg: self._messages.append(msg))

    def tearDown(self):
        qInstallMessageHandler(self._prev_handler)
        fails = [m for m in self._messages if "FAIL!" in m]
        self.assertEqual(fails, [], "QAbstractItemModelTester が不整合を検出しました")

    def _model(self, pkgs, rels, tester=False, eager=False):
        g = rg.build_graph(make_root(pkgs, rels))
        m = RelTreeModel()
        if tester:
            self.tester = QAbstractItemModelTester(m, QAbstractItemModelTester.FailureReportingMode.Warning)
        m.set_graph(g, eager=eager)
        return m

    def test_model_is_consistent_for_dag_orphans_and_cycles(self):
        for pkgs, rels in (
            ("ABCDE", [("A", "B"), ("B", "C"), ("A", "C"), ("C", "D")]),          # DAG + 孤立 E
            ("ABCD", [("A", "B"), ("A", "C"), ("B", "D"), ("C", "D")]),           # 同じパッケージが 2 か所に出る
            ("ABC", [("A", "B"), ("B", "C"), ("C", "A")]),                        # 循環
            ("AB", [("A", "A"), ("A", "B")]),                                     # 自己ループ
            ("ABCD", [("A", "B"), ("B", "A"), ("C", "D")]),                       # 循環 + 別の木
        ):
            self._model(pkgs, rels, tester=True, eager=True)

    def test_eager_model_has_same_structure_as_lazy(self):
        rels = [("A", "B"), ("B", "C"), ("A", "C"), ("C", "D")]
        lazy, eager = self._model("ABCDE", rels), self._model("ABCDE", rels, eager=True)
        expand_all(lazy)

        def shape(m, idx=None):
            idx = idx if idx is not None else m.index(-1, -1)
            return [(m.node_of(m.index(r, 0, idx)).key, shape(m, m.index(r, 0, idx)))
                    for r in range(m.rowCount(idx))]
        self.assertEqual(shape(lazy), shape(eager))

    def test_fetch_more_emits_consistent_insert_signals(self):
        m = self._model("ABC", [("A", "B"), ("A", "C")])
        log = []
        m.rowsAboutToBeInserted.connect(lambda p, f, l: log.append(("about", p.row(), f, l)))
        m.rowsInserted.connect(lambda p, f, l: log.append(("done", p.row(), f, l)))
        a = m.index(0, 0)
        self.assertTrue(m.canFetchMore(a))
        m.fetchMore(a)
        self.assertEqual(log, [("about", 0, 0, 1), ("done", 0, 0, 1)])
        self.assertEqual(m.rowCount(a), 2)
        self.assertFalse(m.canFetchMore(a))
        m.fetchMore(a)                                                               # 2 回目は何もしない
        self.assertEqual(len(log), 2)

    def test_only_column_zero_can_have_children(self):
        m = self._model("AB", [("A", "B")])
        a1 = m.index(0, 1)                                                           # A の行の 2 列目
        self.assertTrue(a1.isValid())
        self.assertFalse(m.hasChildren(a1))
        self.assertFalse(m.canFetchMore(a1))
        self.assertEqual(m.rowCount(a1), 0)
        self.assertFalse(m.index(0, 0, a1).isValid())
        m.fetchMore(a1)                                                              # 何も起きない
        self.assertEqual(m.rowCount(m.index(0, 0)), 0)

    def test_top_level_order_and_group(self):
        m = self._model("ABZ", [("A", "B")])
        kinds = [m.node_of(m.index(r, 0)).kind for r in range(m.rowCount())]
        self.assertEqual(kinds, ["package", "group"])                              # 孤立グループは末尾
        self.assertEqual(m.node_of(m.index(0, 0)).pid, sid("A"))
        group = m.index(1, 0)
        self.assertTrue(m.hasChildren(group))
        self.assertEqual(m.rowCount(group), 0)                                     # 展開するまで作らない
        self.assertTrue(m.canFetchMore(group))
        m.fetchMore(group)
        self.assertEqual(m.rowCount(group), 1)

    def test_no_orphan_group_when_no_orphans(self):
        m = self._model("AB", [("A", "B")])
        self.assertEqual([m.node_of(m.index(r, 0)).kind for r in range(m.rowCount())], ["package"])

    def test_lazy_children(self):
        m = self._model("ABC", [("A", "B"), ("B", "C")])
        a = m.index(0, 0)
        self.assertEqual(m.rowCount(a), 0)
        self.assertTrue(m.hasChildren(a))
        m.fetchMore(a)
        self.assertEqual(m.rowCount(a), 1)
        self.assertFalse(m.canFetchMore(a))
        leaf = m.find_path([sid("A"), sid("B"), sid("C")])
        self.assertFalse(m.hasChildren(leaf))

    def test_duplicate_occurrence_marker_and_highlight(self):
        m = self._model("ABCD", [("A", "B"), ("A", "C"), ("B", "D"), ("C", "D")])
        first = m.find_path([sid("A"), sid("B"), sid("D")])
        second = m.find_path([sid("A"), sid("C"), sid("D")])
        for idx in (first, second):
            node = m.node_of(idx)
            self.assertIn("×2", m.data(m.index_of(node, COL_STATE)))
            self.assertIn("1", m.data(m.index_of(node, 0), Qt.ItemDataRole.ToolTipRole))   # 他 1 箇所に出現
        m.set_highlight(sid("D"))
        self.assertIsNotNone(m.data(first, Qt.ItemDataRole.BackgroundRole))
        self.assertIsNone(m.data(m.find_path([sid("A"), sid("B")]), Qt.ItemDataRole.BackgroundRole))

    def test_cycle_node(self):
        m = self._model("ABC", [("A", "B"), ("B", "C"), ("C", "A")])
        self.assertEqual(len(m.cycles), 1)
        idx = m.find_path([sid("A"), sid("B"), sid("C"), sid("A")])
        self.assertTrue(idx.isValid())
        node = m.node_of(idx)
        self.assertEqual(node.kind, "cycle")
        self.assertFalse(m.hasChildren(idx))
        self.assertEqual(m.cycle_path(node), [sid("A"), sid("B"), sid("C")])
        self.assertIn(sid("C"), m.data(idx, Qt.ItemDataRole.ToolTipRole))            # ツールチップに循環パス

    def test_pending_marks(self):
        from core.relationship_edit import EditSession
        g = rg.build_graph(make_root("ABC", [("A", "B")]))
        s = EditSession(g)
        s.add_link(sid("A"), sid("C"), "DEPENDS_ON")
        m = RelTreeModel()
        m.set_graph(g)
        node = m.node_of(m.find_path([sid("A"), sid("C")]))
        self.assertIn("追加", m.data(m.index_of(node, COL_STATE)))
        old = m.node_of(m.find_path([sid("A"), sid("B")]))
        self.assertNotIn("追加", m.data(m.index_of(old, COL_STATE)))


# ---------------------------------------------------------------------------
# 2. 操作（ドロップ・undo・検索ほか）
# ---------------------------------------------------------------------------

class OperationTest(DialogBase):
    def test_initial_state(self):
        self.assertFalse(self.sess().dirty)
        self.assertFalse(self.dlg.btn_apply.isEnabled())
        self.assertFalse(self.dlg.btn_undo.isEnabled())
        self.assertFalse(self.dlg.btn_cycles.isEnabled())
        self.assertEqual(self.model.orphans, [sid("E")])

    def test_move_with_subtree(self):
        src, tgt = self.node("A", "B"), self.node("A", "D")
        self.assertTrue(self.dlg._evaluate_drop([src], tgt, False).ok)
        self.dlg._perform_drop([src], tgt, False)
        self.assertIn(self.key("D", "B"), self.links())
        self.assertNotIn(self.key("A", "B"), self.links())
        self.assertIn(self.key("B", "C"), self.links())                              # 子孫はそのまま付いてくる
        self.assertTrue(self.sess().dirty)
        self.assertTrue(self.dlg.btn_apply.isEnabled())
        self.assertTrue(self.dlg.windowTitle().endswith("*"))
        self.assertIsNotNone(self.node("A", "D", "B", "C"))                          # ツリーにも反映

    def test_copy_keeps_old_parent(self):
        src, tgt = self.node("A", "B", "C"), self.node("A", "D")
        self.assertTrue(self.dlg._evaluate_drop([src], tgt, True).ok)
        self.dlg._perform_drop([src], tgt, True)
        self.assertIn(self.key("B", "C"), self.links())
        self.assertIn(self.key("D", "C"), self.links())
        self.assertIn("×2", self.model.data(self.model.index_of(self.node("A", "D", "C"), COL_STATE)))

    def test_cycle_is_rejected_with_reason(self):
        src, tgt = self.node("A"), self.node("A", "B", "C")
        v = self.dlg._evaluate_drop([src], tgt, False)
        self.assertFalse(v.ok)
        self.assertIn("→", v.text)
        before = self.links()
        self.dlg._perform_drop([src], tgt, False)
        self.assertEqual(self.links(), before)
        self.assertFalse(self.sess().dirty)

    def test_self_duplicate_and_same_parent_are_rejected(self):
        a, b = self.node("A"), self.node("A", "B")
        self.assertFalse(self.dlg._evaluate_drop([a], a, False).ok)                  # 自分自身
        self.assertFalse(self.dlg._evaluate_drop([b], a, False).ok)                  # すでにその親の下
        self.assertFalse(self.dlg._evaluate_drop([b], a, True).ok)                   # コピーは重複

    def test_orphan_is_linked_with_selected_type(self):
        src, tgt = self.node("ORPHAN", "E"), self.node("A", "D")
        self.assertTrue(self.dlg._evaluate_drop([src], tgt, False).ok)
        self.dlg._perform_drop([src], tgt, False)
        self.assertIn(self.key("D", "E"), self.links())
        self.assertEqual(self.model.orphans, [])
        self.assertEqual([self.model.node_of(self.model.index(r, 0)).kind
                          for r in range(self.model.rowCount())], ["package"])       # グループは消える

    def test_move_to_top_level(self):
        src = self.node("A", "B")
        self.assertTrue(self.dlg._evaluate_drop([src], None, False).ok)
        self.assertFalse(self.dlg._evaluate_drop([src], None, True).ok)              # コピーは不可
        self.assertFalse(self.dlg._evaluate_drop([self.node("A")], None, False).ok)  # すでに最上位
        self.dlg._perform_drop([src], None, False)
        self.assertIn(sid("B"), self.model.roots)

    def test_drop_on_orphan_group_removes_parent_links(self):
        group = self.node("ORPHAN")
        d = self.node("A", "D")
        self.assertFalse(self.dlg._evaluate_drop([d], group, True).ok)               # コピーは不可
        self.assertTrue(self.dlg._evaluate_drop([d], group, False).ok)
        with mock.patch.object(QMessageBox, "question", return_value=NO):
            self.dlg._perform_drop([d], group, False)
        self.assertIn(self.key("A", "D"), self.links())                              # 確認で「いいえ」なら変わらない
        with mock.patch.object(QMessageBox, "question", return_value=YES):
            self.dlg._perform_drop([d], group, False)
        self.assertNotIn(self.key("A", "D"), self.links())
        self.assertIn(sid("D"), self.model.orphans)                                  # 他の関係が無いので孤立へ

    def test_cycle_node_is_not_a_drop_target(self):
        self.make("ABC", [("A", "B"), ("B", "C"), ("C", "A")])
        cyc = self.node("A", "B", "C", "A")
        self.assertEqual(cyc.kind, "cycle")
        self.assertFalse(self.dlg._evaluate_drop([self.node("A")], cyc, False).ok)

    def test_selection_drops_descendants_of_selected_nodes(self):
        a_b, a_b_c, a_d = self.node("A", "B"), self.node("A", "B", "C"), self.node("A", "D")
        self.select(a_b, a_b_c, a_d)
        picked = self.dlg.tree.source_nodes()
        self.assertEqual({n.pid for n in picked}, {sid("B"), sid("D")})              # C は B と一緒に動く

    def test_multi_drop_partial_result(self):
        # D と C を B の下へ。C は B の子なので不可（すでにその親の下）、D は可
        c, d, b = self.node("A", "B", "C"), self.node("A", "D"), self.node("A", "B")
        v = self.dlg._evaluate_drop([c, d], b, False)
        self.assertTrue(v.ok)
        self.assertIn("1", v.text)
        self.dlg._perform_drop([c, d], b, False)
        self.assertIn(self.key("B", "D"), self.links())
        self.assertIn("1", self.dlg.status.text())

    def test_undo_redo_and_revert_all(self):
        base = self.links()
        self.dlg._perform_drop([self.node("A", "D")], self.node("A", "B"), False)
        self.dlg._perform_drop([self.node("ORPHAN", "E")], self.node("A"), False)
        self.assertNotEqual(self.links(), base)
        self.dlg._undo()
        self.dlg._undo()
        self.assertEqual(self.links(), base)
        self.assertFalse(self.dlg.btn_undo.isEnabled())
        self.assertTrue(self.dlg.btn_redo.isEnabled())
        self.dlg._redo()
        self.assertIn(self.key("B", "D"), self.links())
        with mock.patch.object(QMessageBox, "question", return_value=YES):
            self.dlg._revert_all()
        self.assertEqual(self.links(), base)
        self.assertFalse(self.sess().dirty)

    def test_delete_key_removes_selected_links(self):
        self.select(self.node("A", "D"), self.node("A", "B", "C"))
        self.dlg._delete_selected()
        self.assertNotIn(self.key("A", "D"), self.links())
        self.assertNotIn(self.key("B", "C"), self.links())

    def test_cut_cycle_removes_the_link(self):
        self.make("ABC", [("A", "B"), ("B", "C"), ("C", "A")])
        self.assertEqual(len(self.model.cycles), 1)
        self.assertTrue(self.dlg.btn_cycles.isEnabled())
        self.dlg._remove_links([self.node("A", "B", "C")])                           # B→C を切る
        self.assertEqual(len(self.model.cycles), 0)
        self.assertFalse(self.dlg.btn_cycles.isEnabled())

    def test_remove_all_links_of_a_package(self):
        self.make("ABC", [("A", "B"), ("B", "C"), ("C", "A")])
        self.dlg._remove_all([self.node("A")])
        self.assertTrue(all(sid("A") not in (k[0], k[2]) for k in self.links()))
        self.assertEqual(len(self.links()), 1)                                       # B→C だけ残る
        self.assertTrue(self.dlg._session.undo())
        self.assertEqual(len(self.sess().graph.links), 3)

    def test_change_type_duplicate_is_rejected(self):
        self.make("AB", [("A", "B"), ("A", "B", "CONTAINS")])
        self.dlg._type_actions["CONTAINS"].setChecked(True)
        before = self.links()
        self.dlg._change_type([self.node("A", "B")], "CONTAINS")                     # A→B CONTAINS はすでにある
        self.assertEqual(self.links(), before)
        self.assertFalse(self.sess().dirty)

    def test_change_type(self):
        self.make("ABC", [("A", "B"), ("B", "C", "CONTAINS")])
        self.dlg._type_actions["CONTAINS"].setChecked(True)
        link = self.node("A", "B").link
        self.dlg._change_type([self.node("A", "B")], "CONTAINS")
        self.assertIn(self.key("A", "B", "CONTAINS"), self.links())
        self.assertNotIn(link.key, self.links())
        plan = self.sess().build_plan()
        self.assertEqual((len(plan.added), len(plan.removed), len(plan.modified)), (0, 0, 1))

    def test_view_types_toggle_and_discard_confirmation(self):
        self.make("ABC", [("A", "B"), ("B", "C", "CONTAINS")])
        self.assertEqual(self.dlg._view_types, ["DEPENDS_ON"])
        self.dlg._type_actions["CONTAINS"].setChecked(True)
        self.assertEqual(self.dlg._view_types, ["DEPENDS_ON", "CONTAINS"])
        self.assertEqual(len(self.sess().graph.links), 2)
        items = [self.dlg.combo_new_type.itemText(i) for i in range(self.dlg.combo_new_type.count())]
        self.assertIn("CONTAINS", items)
        # 未適用の変更があるときは確認が出る。「いいえ」なら元のまま
        self.dlg._perform_drop([self.node("A", "B", "C")], self.node("A"), False)   # CONTAINS の B→C を A の下へ
        self.assertTrue(self.sess().dirty)
        with mock.patch.object(QMessageBox, "question", return_value=NO):
            self.dlg._type_actions["CONTAINS"].setChecked(False)
        self.assertEqual(self.dlg._view_types, ["DEPENDS_ON", "CONTAINS"])
        self.assertTrue(self.dlg._type_actions["CONTAINS"].isChecked())
        self.assertTrue(self.sess().dirty)

    def test_cannot_uncheck_the_last_type(self):
        self.dlg._type_actions["DEPENDS_ON"].setChecked(False)
        self.assertEqual(self.dlg._view_types, ["DEPENDS_ON"])
        self.assertTrue(self.dlg._type_actions["DEPENDS_ON"].isChecked())

    def test_search_and_reveal(self):
        self.dlg.search.setText("spdxref-c")
        self.assertEqual(self.dlg._hits, [sid("C")])
        self.dlg._find(+1)
        cur = self.model.node_of(self.dlg.tree.currentIndex())
        self.assertEqual(cur.pid, sid("C"))
        self.assertEqual(self.model.path_of(cur), [sid("A"), sid("B"), sid("C")])
        self.dlg.search.setText("spdxref-e")                                         # 孤立パッケージ
        self.dlg._find(+1)
        cur = self.model.node_of(self.dlg.tree.currentIndex())
        self.assertEqual(cur.pid, sid("E"))
        self.assertEqual(cur.parent.kind, "group")
        self.dlg.search.setText("zzz")
        self.dlg._find(+1)
        self.assertEqual(self.dlg._hits, [])

    def test_selection_highlights_other_occurrences(self):
        self.make("ABCD", [("A", "B"), ("A", "C"), ("B", "D"), ("C", "D")])
        self.dlg.tree.setCurrentIndex(self.model.index_of(self.node("A", "B", "D")))
        self.assertEqual(self.model._hl, sid("D"))

    def test_expanded_state_survives_refresh(self):
        idx = self.model.index_of(self.node("A", "B"))
        self.dlg.tree.expand(self.model.parent(idx))
        self.dlg.tree.expand(idx)
        self.dlg._perform_drop([self.node("ORPHAN", "E")], self.node("A", "D"), False)
        idx = self.model.find_path([sid("A"), sid("B")])
        self.assertTrue(self.dlg.tree.isExpanded(idx))
        self.assertTrue(self.dlg.tree.isExpanded(self.model.find_path([sid("A")])))

    def test_jump_to_main_tree(self):
        self.dlg._jump_main(sid("C"))
        self.assertEqual(self.jumped, [self.root.children[1].children[2]])


# ---------------------------------------------------------------------------
# 3. ビュー（ドラッグ中の判定・ドロップ）
# ---------------------------------------------------------------------------

class DragViewTest(DialogBase):
    def test_drag_move_reports_verdict_and_draws_frame(self):
        view = self.dlg.tree
        hints = []
        view.hint.connect(lambda text, ok: hints.append((text, ok)))
        view._drag_sources = [self.node("A", "B")]
        tgt = self.node("A", "D")
        v = view.drag_move(tgt, self.model.index_of(tgt), False)
        self.assertTrue(v.ok)
        self.assertEqual(hints[-1][1], True)
        self.assertIsNotNone(view._drop_index)
        view.drag_move(tgt, self.model.index_of(tgt), False)                         # 同じ条件では再判定しない
        self.assertEqual(len(hints), 1)

        view._drag_sources = [self.node("A")]                                        # 自分の子孫の下は不可
        bad_tgt = self.node("A", "B", "C")
        bad = view.drag_move(bad_tgt, self.model.index_of(bad_tgt), False)
        self.assertFalse(bad.ok)
        self.assertEqual(hints[-1][1], False)
        self.assertIn("→", hints[-1][0])
        view.grab()                                                                  # 枠の描画で例外が出ない

    def test_drag_move_to_empty_area_means_top_level(self):
        view = self.dlg.tree
        view._drag_sources = [self.node("A", "B")]
        v = view.drag_move(None, self.model.index_of(self.model._root), False)
        self.assertTrue(v.ok)
        self.assertTrue(view._drop_top)
        view.grab()

    def test_ctrl_changes_the_verdict_text(self):
        view = self.dlg.tree
        view._drag_sources = [self.node("A", "B", "C")]
        tgt = self.node("A", "D")
        move = view.drag_move(tgt, self.model.index_of(tgt), False)
        copy = view.drag_move(tgt, self.model.index_of(tgt), True)
        self.assertTrue(move.ok and copy.ok)
        self.assertNotEqual(move.text, copy.text)

    def test_drop_onto_performs_the_change(self):
        view = self.dlg.tree
        view._drag_sources = [self.node("A", "D")]
        self.assertTrue(view.drop_onto(self.node("A", "B"), False, defer=False))
        self.assertIn(self.key("B", "D"), self.links())
        view._drag_sources = []
        self.assertFalse(view.drop_onto(None, False, defer=False))                   # ドラッグ中でなければ何もしない

    def test_deferred_drop_runs_after_event_loop(self):
        view = self.dlg.tree
        view._drag_sources = [self.node("A", "D")]
        view.drop_onto(self.node("A", "B"), False)
        self.assertNotIn(self.key("B", "D"), self.links())                           # まだ実行されていない
        QTest.qWait(50)
        self.assertIn(self.key("B", "D"), self.links())


# ---------------------------------------------------------------------------
# 4. 適用・閉じる・外部変更
# ---------------------------------------------------------------------------

class ApplyTest(DialogBase):
    def test_apply_updates_sbom_and_resets_session(self):
        self.dlg._perform_drop([self.node("A", "B", "C")], self.node("A"), False)   # 付け替え
        self.dlg._perform_drop([self.node("ORPHAN", "E")], self.node("A", "D"), False)  # 追加
        self.dlg._perform_drop([self.node("A", "D")], None, False)                   # A→D を外す（削除）
        with mock.patch.object(RelationshipDialog, "_confirm_apply", return_value=True):
            self.assertTrue(self.dlg._apply())
        got = triples(self.root)
        self.assertIn((sid("A"), "DEPENDS_ON", sid("C")), got)
        self.assertIn((sid("D"), "DEPENDS_ON", sid("E")), got)
        self.assertNotIn((sid("A"), "DEPENDS_ON", sid("D")), got)
        self.assertNotIn((sid("B"), "DEPENDS_ON", sid("C")), got)
        self.assertIn((sid("A"), "DESCRIBES", sid("B")), got)                        # 表示外は無改変
        self.assertFalse(self.sess().dirty)
        self.assertFalse(self.dlg.btn_apply.isEnabled())
        self.assertFalse(self.dlg.windowTitle().endswith("*"))

    def test_cancel_in_confirmation_keeps_pending_changes(self):
        self.dlg._perform_drop([self.node("A", "D")], self.node("A", "B"), False)
        before = triples(self.root)
        with mock.patch.object(RelationshipDialog, "_confirm_apply", return_value=False):
            self.assertFalse(self.dlg._apply())
        self.assertEqual(triples(self.root), before)
        self.assertTrue(self.sess().dirty)

    def test_callback_returning_none_keeps_pending_changes(self):
        self.dlg._apply_cb = lambda plan: None
        self.dlg._perform_drop([self.node("A", "D")], self.node("A", "B"), False)
        with mock.patch.object(RelationshipDialog, "_confirm_apply", return_value=True):
            self.assertFalse(self.dlg._apply())
        self.assertTrue(self.sess().dirty)

    def test_apply_with_nothing_to_do(self):
        self.assertTrue(self.dlg._apply())

    def test_confirm_discard(self):
        self.assertTrue(self.dlg.confirm_discard())                                  # 変更が無ければ確認しない
        self.dlg._perform_drop([self.node("A", "D")], self.node("A", "B"), False)
        with mock.patch.object(QMessageBox, "question", return_value=NO):
            self.assertFalse(self.dlg.confirm_discard())
        with mock.patch.object(QMessageBox, "question", return_value=YES):
            self.assertTrue(self.dlg.confirm_discard())

    def test_reload_after_external_change(self):
        self.dlg._perform_drop([self.node("A", "D")], self.node("A", "B"), False)
        # 外部で Package が増え、relationship が変わった想定
        self.root.children[1].children.append(FakeNode("package", {"SPDXID": sid("F"), "name": "F"}))
        self.dlg.reload()
        self.assertFalse(self.sess().dirty)                                          # 作り直しで未適用は破棄
        self.assertIn(sid("F"), self.model.orphans)

    def test_reload_closes_when_sbom_is_gone(self):
        self.root = None
        self.dlg.reload()
        self.assertTrue(self.dlg._force)

    def test_close_with_pending_changes_asks(self):
        self.dlg._perform_drop([self.node("A", "D")], self.node("A", "B"), False)

        def choose(choice_text):
            """QMessageBox を差し替えて、押されたボタンを指定し、_confirm_close の結果を返す"""
            box_cls = mock.MagicMock()
            inst = box_cls.return_value
            buttons = {}

            def add_button(text, role):
                buttons[text] = object()
                return buttons[text]

            inst.addButton.side_effect = add_button
            inst.clickedButton.side_effect = lambda: buttons.get(choice_text)
            with mock.patch("ui.relationship_dialog.QMessageBox", box_cls):
                return self.dlg._confirm_close()

        self.assertFalse(choose("キャンセル"))
        self.assertTrue(self.sess().dirty)
        self.assertTrue(choose("破棄して閉じる"))

    def test_finished_is_emitted_when_closed(self):
        """閉じたことをメイン画面が知るための finished が出ること（出ないと、2 回目に開けなくなる）"""
        got = []
        self.dlg.finished.connect(lambda *_: got.append(1))
        self.dlg.show()
        pump()
        self.dlg.close()
        self.assertEqual(got, [1])

    def test_finished_is_emitted_after_discarding_changes(self):
        got = []
        self.dlg.finished.connect(lambda *_: got.append(1))
        self.dlg.show()
        self.dlg._perform_drop([self.node("A", "D")], self.node("A", "B"), False)
        with mock.patch.object(RelationshipDialog, "_confirm_close", return_value=True):
            self.dlg.close()
        self.assertEqual(got, [1])

    def test_close_is_cancelled_without_finished(self):
        got = []
        self.dlg.finished.connect(lambda *_: got.append(1))
        self.dlg.show()
        with mock.patch.object(RelationshipDialog, "_confirm_close", return_value=False):
            self.assertFalse(self.dlg.close())
        self.assertEqual(got, [])
        self.assertTrue(self.dlg.isVisible())


# ---------------------------------------------------------------------------
# 5. 描画
# ---------------------------------------------------------------------------

class RenderTest(DialogBase):
    PKGS = "ABCDE"
    RELS = [("A", "B"), ("B", "C"), ("C", "A"), ("A", "D")]

    def test_grab_in_light_and_dark(self):
        self.dlg.show()
        pump()
        expand_all(self.model)
        self.dlg.tree.expandAll()
        for mode in ("light", "dark", "light"):
            theme.apply_theme(_app, mode)
            pump()
            pix = self.dlg.grab()
            self.assertFalse(pix.isNull())
            self.assertGreater(pix.width(), 100)
        self.assertEqual(len(self.model.cycles), 1)
        self.assertTrue(self.dlg.btn_cycles.isEnabled())
        self.assertIn("1", self.dlg.btn_cycles.text())

    def test_english_ui_builds(self):
        try:
            i18n.set_language("en")
            self.make("AB", [("A", "B")])
            self.assertNotIn("relview.", self.dlg.windowTitle())
            self.assertNotIn("relview.", self.dlg.btn_apply.text())
            self.assertNotIn("relview.", self.dlg.summary.text())
            self.dlg.grab()
        finally:
            i18n.set_language("ja")


# ---------------------------------------------------------------------------
# 6. 規模
# ---------------------------------------------------------------------------

class ScaleTest(unittest.TestCase):
    def test_20000_packages(self):
        n = 20_000
        pk = [FakeNode("package", {"SPDXID": f"p{i}", "name": f"n{i}"}) for i in range(n)]
        rl = []
        for i in range(1, n):
            for parent in {i // 2, i // 3}:                                          # 2 つの親（重複しない）
                rl.append(FakeNode("relationship", {"spdxElementId": f"p{parent}", "relationshipType": "DEPENDS_ON",
                                                    "relatedSpdxElement": f"p{i}"}))
        root = FakeNode("document", children=[FakeNode("packages_folder", children=pk),
                                              FakeNode("relations_folder", children=rl)])
        t0 = time.time()
        dlg = RelationshipDialog(lambda: root, lambda plan: None, lambda node: True)
        try:
            t_open = time.time() - t0
            dlg.show()
            pump()
            # 深い所まで展開して、リンクを 1 本付け替える
            path = rg.find_display_path(dlg._session.graph, "p19999")
            idx = dlg._model.find_path(path)
            self.assertTrue(idx.isValid())
            dlg.tree.setCurrentIndex(idx)
            t1 = time.time()
            node = dlg._model.node_of(idx)
            before = len(dlg._session.graph.links)
            dlg._perform_drop([node], dlg._model.node_of(dlg._model.find_path(["p0"])), True)
            t_edit = time.time() - t1
            self.assertEqual(len(dlg._session.graph.links), before + 1)               # 実際にコピーされた
            print(f"\n  [ui scale] open: {t_open:.1f}s / one edit + refresh: {t_edit:.1f}s")
            self.assertLess(t_open, 30)
            self.assertLess(t_edit, 15)
        finally:
            dlg.force_close()
            dlg.deleteLater()


if __name__ == "__main__":
    unittest.main()
