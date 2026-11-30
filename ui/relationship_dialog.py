# ui/relationship_dialog.py
# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 XZ Manj
"""
Relationship 編集ウィンドウ（非モーダルの独立ウィンドウ）。

* RelTreeModel: パッケージの親→子ツリー。子は展開するときに作る（遅延）。
  同じパッケージが複数の親の下に現れるのは正常（出現ごとに別ノード）。
  祖先と同じパッケージに戻るときは、展開せず「🔁 循環」ノードにする。
  「関係なし（孤立）」は、末尾の疑似グループにまとめる。
* RelTreeView: ドラッグ＆ドロップ（移動 / Ctrl でコピー）の可否をドラッグ中にリアルタイムで示す。
* 編集は core.relationship_edit.EditSession の作業コピーで行い、「適用」で SBOM に反映する。
  ツリー・循環・ドロップ判定のロジックは core 側（Qt 非依存）。ここは表示と操作だけ。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, Iterator, List, Optional, Set

from PySide6.QtCore import QAbstractItemModel, QEvent, QMimeData, QModelIndex, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QCursor, QFont, QIcon, QKeySequence, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QListWidget, QMenu, QMessageBox, QPushButton, QToolButton, QTreeView, QVBoxLayout,
)

from core.i18n import t
from core.relationship_edit import ApplyResult, EditSession, RelPlan
from core.relationship_graph import (
    DEFAULT_VIEW_TYPES, NEW_LINK_TYPES, ORPHAN_KEY, Link, RelGraph, build_graph, check_drop,
    cyclic_link_keys, find_cycles, find_display_path, format_cycle,
)
from ui import theme

MIME_TYPE = "application/x-sbomcraft-relnodes"
NODE_ROLE = Qt.ItemDataRole.UserRole + 1
MAX_RESTORE_PATHS = 3000          # 再描画のあとに開き直す展開状態の上限
MAX_EVAL_SOURCES = 200            # ドラッグ中の可否判定で調べる件数の上限（実際のドロップでは全件処理する）

COL_NAME, COL_VERSION, COL_ID, COL_TYPE, COL_STATE = range(5)


# ---------------------------------------------------------------------------
# ツリーモデル
# ---------------------------------------------------------------------------

class RelNode:
    """ツリー上の 1 つの出現。kind: root / package / group（孤立グループ）/ cycle（循環の打ち止め）"""
    __slots__ = ("kind", "pid", "link", "parent", "children", "loaded", "row", "lookup")

    def __init__(self, kind: str, pid: str = "", link: Optional[Link] = None,
                 parent: Optional["RelNode"] = None, loaded: bool = False):
        self.kind = kind
        self.pid = pid
        self.link = link
        self.parent = parent
        self.children: List["RelNode"] = []
        self.loaded = loaded
        self.row = 0
        self.lookup: Optional[Dict[str, "RelNode"]] = None

    @property
    def key(self) -> str:
        return ORPHAN_KEY if self.kind == "group" else self.pid


class RelTreeModel(QAbstractItemModel):
    HEADER_KEYS = ["relview.col.name", "relview.col.version", "relview.col.spdxid",
                   "relview.col.type", "relview.col.state"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.graph: Optional[RelGraph] = None
        self._root = RelNode("root", loaded=True)
        self._by_pid: Dict[str, List[RelNode]] = {}
        self._cyc: Set = set()
        self._hl: Optional[str] = None
        self.cycles: List[List[str]] = []
        self.roots: List[str] = []
        self.orphans: List[str] = []

    # -- グラフの設定 -----------------------------------------------------------

    def set_graph(self, graph: Optional[RelGraph], eager: bool = False) -> None:
        """eager=True は全ノードを先に作る（テスト用。QAbstractItemModelTester は fetchMore を
        modelReset の処理中に同期で呼ぶため、遅延展開のモデルとは相性が悪い）。通常は使わない。"""
        self.beginResetModel()
        self.graph = graph
        self._by_pid = {}
        self._hl = None
        self._root = RelNode("root", loaded=True)
        if graph is None:
            self._cyc, self.cycles, self.roots, self.orphans = set(), [], [], []
        else:
            self._cyc = cyclic_link_keys(graph)
            self.cycles = find_cycles(graph)
            self.roots = graph.roots()
            self.orphans = graph.orphans()
            kids = [self._new_node("package", pid, None, self._root) for pid in self.roots]
            if self.orphans:
                kids.append(RelNode("group", "", None, self._root))
            for i, k in enumerate(kids):
                k.row = i
            self._root.children = kids
            if eager:
                self._load_all()
        self.endResetModel()

    def _load_all(self) -> None:
        stack = list(self._root.children)
        while stack:
            node = stack.pop()
            if node.loaded:
                continue
            if self._expected(node) > 0:
                node.children = self._build_children(node)
                stack.extend(node.children)
            node.loaded = True

    def _new_node(self, kind: str, pid: str, link: Optional[Link], parent: RelNode) -> RelNode:
        node = RelNode(kind, pid, link, parent)
        self._by_pid.setdefault(pid, []).append(node)
        return node

    def _build_children(self, node: RelNode) -> List[RelNode]:
        g = self.graph
        if g is None:
            return []
        kids: List[RelNode] = []
        if node.kind == "group":
            kids = [self._new_node("package", pid, None, node) for pid in self.orphans]
        elif node.kind == "package":
            ancestors: Set[str] = set()
            p: Optional[RelNode] = node
            while p is not None and p.kind == "package":
                ancestors.add(p.pid)
                p = p.parent
            for link in g.children(node.pid):
                kind = "cycle" if link.child in ancestors else "package"
                kids.append(self._new_node(kind, link.child, link, node))
        for i, k in enumerate(kids):
            k.row = i
        return kids

    def _expected(self, node: RelNode) -> int:
        if self.graph is None:
            return 0
        if node.kind == "package":
            return len(self.graph.children(node.pid))
        if node.kind == "group":
            return len(self.orphans)
        return 0

    # -- ノードの出し入れ -------------------------------------------------------

    def node_of(self, index: QModelIndex) -> RelNode:
        return index.internalPointer() if index.isValid() else self._root

    def index_of(self, node: RelNode, column: int = 0) -> QModelIndex:
        return QModelIndex() if node.kind == "root" else self.createIndex(node.row, column, node)

    def iter_loaded(self) -> Iterator[RelNode]:
        """読み込み済み（= 一度でも展開された可能性がある）で子を持つノード"""
        stack = [self._root]
        while stack:
            n = stack.pop()
            if n.kind != "root" and n.children:
                yield n
            stack.extend(c for c in n.children if c.loaded and c.children)

    @staticmethod
    def path_of(node: RelNode) -> List[str]:
        keys: List[str] = []
        n: Optional[RelNode] = node
        while n is not None and n.kind != "root":
            keys.append(n.key)
            n = n.parent
        keys.reverse()
        return keys

    def _child_by_key(self, node: RelNode, key: str) -> Optional[RelNode]:
        if node.lookup is None:
            node.lookup = {}
            for c in node.children:
                node.lookup.setdefault(c.key, c)
        return node.lookup.get(key)

    def find_path(self, path: List[str]) -> QModelIndex:
        """最上位からの SPDXID の並びを、モデルのインデックスにする（途中のノードは読み込む）。"""
        node = self._root
        idx = QModelIndex()
        for key in path:
            if self.canFetchMore(idx):
                self.fetchMore(idx)
            child = self._child_by_key(node, key)
            if child is None:
                return QModelIndex()
            node = child
            idx = self.createIndex(node.row, 0, node)
        return idx

    def cycle_path(self, node: RelNode) -> List[str]:
        """循環ノードから見た循環のパス（[祖先, ..., 親]。閉じる点は繰り返さない）"""
        chain: List[str] = []
        p = node.parent
        while p is not None and p.kind == "package":
            chain.append(p.pid)
            if p.pid == node.pid:
                break
            p = p.parent
        chain.reverse()
        return chain

    def set_highlight(self, pid: Optional[str]) -> None:
        """同じパッケージの他の出現を目立たせる"""
        old, self._hl = self._hl, pid
        for key in {old, pid}:
            for node in self._by_pid.get(key or "", ()):
                self.dataChanged.emit(self.createIndex(node.row, 0, node),
                                      self.createIndex(node.row, COL_STATE, node),
                                      [Qt.ItemDataRole.BackgroundRole])

    # -- QAbstractItemModel -----------------------------------------------------

    def index(self, row, column, parent=QModelIndex()):
        if column < 0 or column >= len(self.HEADER_KEYS):
            return QModelIndex()
        if parent.isValid() and parent.column() != 0:          # 子を持てるのは列 0 のインデックスだけ
            return QModelIndex()
        pnode = self.node_of(parent)
        if not 0 <= row < len(pnode.children):
            return QModelIndex()
        return self.createIndex(row, column, pnode.children[row])

    def parent(self, index=None):
        if index is None:                       # QObject.parent() としての呼び出し
            return super().parent()
        if not index.isValid():
            return QModelIndex()
        p = index.internalPointer().parent
        if p is None or p.kind == "root":
            return QModelIndex()
        return self.createIndex(p.row, 0, p)

    def rowCount(self, parent=QModelIndex()):
        if parent.isValid() and parent.column() > 0:
            return 0
        return len(self.node_of(parent).children)

    def columnCount(self, parent=QModelIndex()):
        return len(self.HEADER_KEYS)

    def hasChildren(self, parent=QModelIndex()):
        if parent.isValid() and parent.column() != 0:
            return False
        node = self.node_of(parent)
        if node.loaded:
            return bool(node.children)
        return self._expected(node) > 0

    def canFetchMore(self, parent):
        if parent.isValid() and parent.column() != 0:
            return False
        node = self.node_of(parent)
        return not node.loaded and self._expected(node) > 0

    def fetchMore(self, parent):
        if parent.isValid() and parent.column() != 0:
            return
        node = self.node_of(parent)
        if node.loaded:
            return
        kids = self._build_children(node)
        if kids:
            self.beginInsertRows(parent, 0, len(kids) - 1)
            node.children = kids
            node.loaded = True
            self.endInsertRows()
        else:
            node.loaded = True

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return t(self.HEADER_KEYS[section])
        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.ItemIsDropEnabled
        fl = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        kind = index.internalPointer().kind
        if kind == "package":
            fl |= Qt.ItemFlag.ItemIsDragEnabled | Qt.ItemFlag.ItemIsDropEnabled
        elif kind == "group":
            fl |= Qt.ItemFlag.ItemIsDropEnabled
        return fl

    def mimeTypes(self):
        return [MIME_TYPE]

    def mimeData(self, indexes):
        data = QMimeData()
        data.setData(MIME_TYPE, b"1")           # 実体はビューが選択から取るので、中身は使わない
        return data

    # -- 表示 -------------------------------------------------------------------

    @staticmethod
    def _is_added(link: Optional[Link]) -> bool:
        return link is not None and link.node is None

    @staticmethod
    def _is_modified(link: Optional[Link]) -> bool:
        return link is not None and link.node is not None and link.orig is not None and link.orig != link.key

    def _state_text(self, node: RelNode) -> str:
        parts: List[str] = []
        if self._is_added(node.link):
            parts.append(t("relview.state.added"))
        elif self._is_modified(node.link):
            parts.append(t("relview.state.modified"))
        n = len(self.graph.parents(node.pid)) if self.graph else 0
        if n > 1:
            parts.append(f"×{n}")
        return " ".join(parts)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or self.graph is None:
            return None
        node: RelNode = index.internalPointer()
        col = index.column()
        tok = theme.tokens()

        if role == NODE_ROLE:
            return node
        pkg = self.graph.packages.get(node.pid)
        props = pkg.properties if pkg is not None and isinstance(pkg.properties, dict) else {}
        name = str(props.get("name", node.pid))

        if role == Qt.ItemDataRole.DisplayRole:
            if node.kind == "group":
                return t("relview.group.title", n=len(self.orphans)) if col == COL_NAME else ""
            if col == COL_NAME:
                return t("relview.cycle.node", name=name) if node.kind == "cycle" else name
            if col == COL_VERSION:
                return "" if node.kind == "cycle" else str(props.get("versionInfo", ""))
            if col == COL_ID:
                return node.pid
            if col == COL_TYPE:
                return node.link.rel_type if node.link else ""
            return "🔁" if node.kind == "cycle" else self._state_text(node)

        if role == Qt.ItemDataRole.DecorationRole and col == COL_NAME:
            if node.kind == "group":
                return theme.icon("unlink.svg", tok.warning_fg)
            if node.kind == "cycle":
                return theme.icon("repeat.svg", tok.danger_fg)
            return theme.icon("package.svg")

        if role == Qt.ItemDataRole.ForegroundRole:
            if node.kind == "group":
                return QColor(tok.warning_fg)
            if node.kind == "cycle":
                return QColor(tok.danger_fg)
            if col == COL_ID:
                return QColor(tok.text_muted)
            if col == COL_TYPE and node.link is not None and node.link.key in self._cyc:
                return QColor(tok.danger_fg)
            if self._is_added(node.link):
                return QColor(tok.success_fg)
            if self._is_modified(node.link):
                return QColor(tok.info_fg)
            return None

        if role == Qt.ItemDataRole.BackgroundRole:
            if node.kind == "group":
                return QColor(tok.warning_bg)
            if node.kind == "cycle":
                return QColor(tok.danger_bg)
            if self._hl is not None and node.pid == self._hl:
                return QColor(tok.accent_soft)
            return None

        if role == Qt.ItemDataRole.FontRole:
            if node.kind == "group" or self._is_added(node.link) or self._is_modified(node.link):
                f = QFont()
                f.setBold(True)
                return f
            return None

        if role == Qt.ItemDataRole.ToolTipRole:
            if node.kind == "group":
                return t("relview.group.tip")
            if node.kind == "cycle":
                path = self.cycle_path(node)
                return t("relview.tip.cycle", path=format_cycle(path)) if path else None
            tips = [f"{name}  ({node.pid})"]
            n = len(self.graph.parents(node.pid))
            if n > 1:
                tips.append(t("relview.tip.occurrences", n=n - 1))
            if node.link is not None and node.link.key in self._cyc:
                tips.append(t("relview.tip.cyclic_link"))
            return "\n".join(tips)
        return None


# ---------------------------------------------------------------------------
# ビュー（ドラッグ＆ドロップ）
# ---------------------------------------------------------------------------

@dataclass
class Verdict:
    ok: bool
    text: str = ""


class RelTreeView(QTreeView):
    hint = Signal(str, bool)            # ドラッグ中のメッセージ（空文字でクリア）

    def __init__(self, parent=None):
        super().__init__(parent)
        self.evaluate: Optional[Callable] = None     # (sources, target|None, copy) -> Verdict
        self.perform: Optional[Callable] = None      # (sources, target|None, copy) -> None
        self._drag_sources: List[RelNode] = []
        self._last_key = None
        self._verdict = Verdict(False)
        self._drop_index: Optional[QModelIndex] = None
        self._drop_top = False
        self._drop_ok = False
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setDropIndicatorShown(False)            # 自前で枠を描く（可否で色を変える）
        self.setUniformRowHeights(True)
        self.setIndentation(18)
        self.setAllColumnsShowFocus(True)
        # dragMoveEvent を自前で処理するため、標準の自動スクロールが効かない。タイマーで代わりに行う
        self._scroll_timer = QTimer(self)
        self._scroll_timer.setInterval(40)
        self._scroll_timer.timeout.connect(self._auto_scroll)

    def _auto_scroll(self):
        pos = self.viewport().mapFromGlobal(QCursor.pos())
        if not (0 <= pos.x() <= self.viewport().width()):
            return
        bar = self.verticalScrollBar()
        margin = 28
        if pos.y() < margin:
            bar.setValue(bar.value() - (2 if pos.y() < margin // 2 else 1))
        elif pos.y() > self.viewport().height() - margin:
            bar.setValue(bar.value() + (2 if pos.y() > self.viewport().height() - margin // 2 else 1))

    # -- 選択 -------------------------------------------------------------------

    def selected_nodes(self) -> List[RelNode]:
        return [i.internalPointer() for i in self.selectionModel().selectedRows(0)]

    def source_nodes(self) -> List[RelNode]:
        """ドラッグ対象。選択の中で、祖先も選ばれているものは除く（祖先と一緒に動くため）。"""
        sel = [n for n in self.selected_nodes() if n.kind == "package"]
        ids = {id(n) for n in sel}
        out = []
        for n in sel:
            p = n.parent
            while p is not None and id(p) not in ids:
                p = p.parent
            if p is None:
                out.append(n)
        return out

    # -- ドラッグ ---------------------------------------------------------------

    def startDrag(self, supportedActions):
        sources = self.source_nodes()
        if not sources:
            return
        self._drag_sources = sources
        self._last_key = None
        self._scroll_timer.start()
        try:
            super().startDrag(Qt.DropAction.MoveAction | Qt.DropAction.CopyAction)
        finally:
            self._scroll_timer.stop()
            self._drag_sources = []
            self._set_drop(None, False, False)
            self.hint.emit("", True)

    def _target_at(self, pos):
        idx = self.indexAt(pos)
        return idx, (idx.internalPointer() if idx.isValid() else None)

    def dragEnterEvent(self, event):
        if event.source() is self and self._drag_sources:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if event.source() is not self or not self._drag_sources or self.evaluate is None:
            event.ignore()
            return
        idx, target = self._target_at(event.position().toPoint())
        copy = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        verdict = self.drag_move(target, idx, copy)
        if verdict.ok:
            event.setDropAction(Qt.DropAction.CopyAction if copy else Qt.DropAction.MoveAction)
            event.accept()
        else:
            event.ignore()

    def drag_move(self, target: Optional[RelNode], index: QModelIndex, copy: bool) -> Verdict:
        """ドラッグ中の可否判定と枠・メッセージの更新（イベントから切り出してあり、テストから直接呼べる）。"""
        key = (id(target), copy)
        if key != self._last_key:
            self._last_key = key
            self._verdict = self.evaluate(self._drag_sources, target, copy)
            self._set_drop(index if index.isValid() else None, target is None, self._verdict.ok)
            self.hint.emit(self._verdict.text, self._verdict.ok)
        return self._verdict

    def drop_onto(self, target: Optional[RelNode], copy: bool, defer: bool = True) -> bool:
        """ドロップの実行（テストでは defer=False で即時に実行できる）。"""
        if not self._drag_sources or self.perform is None:
            return False
        sources = list(self._drag_sources)
        self._set_drop(None, False, False)
        if defer:
            QTimer.singleShot(0, lambda: self.perform(sources, target, copy))
        else:
            self.perform(sources, target, copy)
        return True

    def dragLeaveEvent(self, event):
        self._last_key = None
        self._set_drop(None, False, False)
        self.hint.emit("", True)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        if event.source() is not self or not self._drag_sources or self.perform is None:
            event.ignore()
            return
        _, target = self._target_at(event.position().toPoint())
        copy = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        # Qt の標準処理（移動元の行を消す）に回さない。実際の変更は少し後にイベントの外で行う
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        self.drop_onto(target, copy)

    # -- ドロップ先の枠 ---------------------------------------------------------

    def _set_drop(self, index: Optional[QModelIndex], top: bool, ok: bool) -> None:
        self._drop_index = QModelIndex(index) if index is not None else None
        self._drop_top = top
        self._drop_ok = ok
        self.viewport().update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._drop_index is None and not self._drop_top:
            return
        tok = theme.tokens()
        painter = QPainter(self.viewport())
        pen = QPen(QColor(tok.success if self._drop_ok else tok.danger), 2)
        if self._drop_top:
            pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        if self._drop_index is not None and self._drop_index.isValid():
            rect = self.visualRect(self._drop_index)
            rect.setLeft(0)
            rect.setRight(self.viewport().width() - 1)
            painter.drawRect(rect.adjusted(1, 1, -1, -1))
        elif self._drop_top:
            painter.drawRect(self.viewport().rect().adjusted(1, 1, -1, -1))
        painter.end()


# ---------------------------------------------------------------------------
# 循環の一覧
# ---------------------------------------------------------------------------

class CycleListDialog(QDialog):
    def __init__(self, cycles: List[List[str]], parent=None):
        super().__init__(parent)
        self.setWindowTitle(t("relview.cycles.title"))
        self.resize(700, 380)
        self.chosen: Optional[List[str]] = None
        self._cycles = cycles
        lay = QVBoxLayout(self)
        hint = QLabel(t("relview.cycles.hint"))
        hint.setProperty("role", "muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.list = QListWidget()
        for c in cycles:
            self.list.addItem(format_cycle(c))
        self.list.itemDoubleClicked.connect(self._choose)
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        btn = QPushButton(t("relview.cycles.close"))
        btn.clicked.connect(self.reject)
        row.addWidget(btn)
        lay.addLayout(row)

    def _choose(self, item):
        self.chosen = self._cycles[self.list.row(item)]
        self.accept()


# ---------------------------------------------------------------------------
# 編集ウィンドウ
# ---------------------------------------------------------------------------

class RelationshipDialog(QDialog):
    """
    root_getter() -> 現在の SBOM のルートノード（無ければ None）
    apply_callback(plan) -> ApplyResult | None（メイン画面側で SBOM に反映し、None は中止）
    jump_callback(node) -> bool（メインのツリーでノードを選択する）
    """

    def __init__(self, root_getter: Callable, apply_callback: Callable, jump_callback: Callable, parent=None):
        super().__init__(parent)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMaximizeButtonHint
                            | Qt.WindowType.WindowMinimizeButtonHint)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.resize(1150, 740)
        self._root_getter = root_getter
        self._apply_cb = apply_callback
        self._jump_cb = jump_callback
        self._force = False
        self._hits: List[str] = []
        self._hit_pos = -1

        root = self._root()
        self._available = self._available_types(root)
        initial = [ty for ty in DEFAULT_VIEW_TYPES if ty in self._available] or self._available[:1] or list(DEFAULT_VIEW_TYPES)
        self._view_types: List[str] = list(initial)
        self._session = EditSession(build_graph(root, self._view_types))

        self._build_ui()
        self._model.set_graph(self._session.graph)
        self._update_ui()
        if len(self._model.roots) <= 200:
            self.tree.expandToDepth(0)
        self.status.setText(t("relview.status.ready"))

    # -- SBOM -------------------------------------------------------------------

    def _root(self):
        return self._root_getter()

    @staticmethod
    def _available_types(root) -> List[str]:
        found: Set[str] = {"DEPENDS_ON"}
        if root is not None:
            for folder in root.children:
                for node in folder.children:
                    if node.node_type == "relationship" and isinstance(node.properties, dict):
                        ty = node.properties.get("relationshipType")
                        if isinstance(ty, str) and ty:
                            found.add(ty)
        return sorted(found, key=lambda x: (x != "DEPENDS_ON", x))

    # -- UI ---------------------------------------------------------------------

    def _tool_button(self, icon_name: str, fallback_text: str, text: str, tip: str = "") -> QPushButton:
        ico = theme.icon(icon_name)
        btn = QPushButton(ico, " " + text) if ico is not None else QPushButton(f"{fallback_text} {text}")
        if tip:
            btn.setToolTip(tip)
        return btn

    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 10)
        lay.setSpacing(8)

        # --- 1 行目: 表示する型 / 新規リンクの型 / undo・redo / 循環 ---
        row1 = QHBoxLayout()
        self.btn_types = QToolButton()
        self.btn_types.setText(t("relview.toolbar.view_types"))
        self.btn_types.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.types_menu = QMenu(self.btn_types)
        self.btn_types.setMenu(self.types_menu)
        self._build_types_menu()
        row1.addWidget(self.btn_types)

        row1.addSpacing(12)
        row1.addWidget(QLabel(t("relview.toolbar.new_type")))
        self.combo_new_type = QComboBox()
        self.combo_new_type.setToolTip(t("relview.toolbar.new_type_tip"))
        self._fill_new_type_combo()
        row1.addWidget(self.combo_new_type)
        row1.addStretch(1)

        self.btn_undo = self._tool_button("undo-2.svg", "↶", t("relview.btn.undo"))
        self.btn_undo.setProperty("variant", "ghost")
        self.btn_undo.setShortcut(QKeySequence.StandardKey.Undo)
        self.btn_undo.clicked.connect(self._undo)
        row1.addWidget(self.btn_undo)
        self.btn_redo = self._tool_button("redo-2.svg", "↷", t("relview.btn.redo"))
        self.btn_redo.setProperty("variant", "ghost")
        self.btn_redo.setShortcut(QKeySequence.StandardKey.Redo)
        self.btn_redo.clicked.connect(self._redo)
        row1.addWidget(self.btn_redo)
        row1.addSpacing(8)
        self.btn_cycles = QPushButton()
        self.btn_cycles.clicked.connect(self._show_cycles)
        row1.addWidget(self.btn_cycles)
        lay.addLayout(row1)

        # --- 2 行目: 検索 ---
        row2 = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(t("relview.search.placeholder"))
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(320)
        self.search.textChanged.connect(self._on_search_changed)
        self.search.returnPressed.connect(lambda: self._find(+1))
        row2.addWidget(self.search)
        btn_prev = QPushButton("▲")
        btn_prev.setToolTip(t("relview.search.prev"))
        btn_prev.clicked.connect(lambda: self._find(-1))
        btn_next = QPushButton("▼")
        btn_next.setToolTip(t("relview.search.next"))
        btn_next.clicked.connect(lambda: self._find(+1))
        row2.addWidget(btn_prev)
        row2.addWidget(btn_next)
        self.search_label = QLabel("")
        self.search_label.setProperty("role", "muted")
        row2.addWidget(self.search_label)
        row2.addStretch(1)
        lay.addLayout(row2)

        # --- ツリー ---
        self._model = RelTreeModel(self)
        self.tree = RelTreeView()
        self.tree.setModel(self._model)
        self.tree.evaluate = self._evaluate_drop
        self.tree.perform = self._perform_drop
        self.tree.hint.connect(self._on_drag_hint)
        header = self.tree.header()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        for col, width in enumerate((380, 90, 260, 120, 110)):
            self.tree.setColumnWidth(col, width)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        self.tree.selectionModel().currentChanged.connect(self._on_current_changed)
        act_delete = QAction(self.tree)
        act_delete.setShortcut(QKeySequence.StandardKey.Delete)
        act_delete.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        act_delete.triggered.connect(self._delete_selected)
        self.tree.addAction(act_delete)
        lay.addWidget(self.tree, 1)

        # --- 概要 ---
        self.summary = QLabel()
        self.summary.setProperty("role", "muted")
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)
        self.pending = QLabel()
        lay.addWidget(self.pending)

        # --- 下部ボタン ---
        row3 = QHBoxLayout()
        self.status = QLabel()
        self.status.setProperty("role", "muted")
        self.status.setWordWrap(True)
        row3.addWidget(self.status, 1)
        self.btn_revert = QPushButton(t("relview.btn.revert_all"))
        self.btn_revert.clicked.connect(self._revert_all)
        row3.addWidget(self.btn_revert)
        self.btn_apply = QPushButton(t("relview.btn.apply"))
        self.btn_apply.setProperty("variant", "primary")
        self.btn_apply.clicked.connect(self._apply)
        row3.addWidget(self.btn_apply)
        btn_close = QPushButton(t("relview.btn.close"))
        btn_close.setProperty("variant", "ghost")
        btn_close.clicked.connect(self.close)
        row3.addWidget(btn_close)
        lay.addLayout(row3)

    def _build_types_menu(self):
        self.types_menu.clear()
        self._type_actions: Dict[str, QAction] = {}
        for ty in self._available:
            act = self.types_menu.addAction(ty)
            act.setCheckable(True)
            act.setChecked(ty in self._view_types)
            act.toggled.connect(self._on_view_types_toggled)
            self._type_actions[ty] = act

    def _fill_new_type_combo(self):
        view = set(self._view_types)
        items = [ty for ty in NEW_LINK_TYPES if ty in view] or sorted(view)
        current = self.combo_new_type.currentText()
        self.combo_new_type.clear()
        self.combo_new_type.addItems(items)
        if current in items:
            self.combo_new_type.setCurrentText(current)

    def _new_type(self) -> str:
        return self.combo_new_type.currentText() or "DEPENDS_ON"

    # -- 表示の更新 -------------------------------------------------------------

    def _collect_state(self):
        expanded = []
        for node in self._model.iter_loaded():
            if self.tree.isExpanded(self._model.index_of(node)):
                expanded.append(self._model.path_of(node))
                if len(expanded) >= MAX_RESTORE_PATHS:
                    break
        cur = self.tree.currentIndex()
        current = self._model.path_of(self._model.node_of(cur)) if cur.isValid() else None
        return expanded, current

    def _restore_state(self, expanded, current, extra_paths=()):
        paths = sorted([p for p in (*expanded, *extra_paths) if p], key=len)
        self.tree.setUpdatesEnabled(False)
        try:
            for path in paths:
                idx = self._model.find_path(path)
                if idx.isValid():
                    self.tree.expand(idx)
            if current:
                idx = self._model.find_path(current)
                if idx.isValid():
                    self.tree.setCurrentIndex(idx)
        finally:
            self.tree.setUpdatesEnabled(True)

    def _refresh(self, extra_paths=()):
        """編集のあと、ツリーを作り直して展開状態・選択を戻す"""
        expanded, current = self._collect_state()
        self._model.set_graph(self._session.graph)
        self._restore_state(expanded, current, extra_paths)
        self._update_ui()

    def _update_ui(self):
        sess = self._session
        g = sess.graph
        self.btn_undo.setEnabled(sess.can_undo)
        self.btn_redo.setEnabled(sess.can_redo)
        plan = sess.build_plan()
        self.btn_apply.setEnabled(not plan.is_empty)
        self.btn_revert.setEnabled(sess.dirty)
        n_cycles = len(self._model.cycles)
        self.btn_cycles.setText(t("relview.btn.cycles", n=n_cycles))
        self.btn_cycles.setEnabled(n_cycles > 0)
        self.btn_cycles.setProperty("variant", "danger" if n_cycles else "ghost")
        self.btn_cycles.style().unpolish(self.btn_cycles)
        self.btn_cycles.style().polish(self.btn_cycles)
        self.summary.setText(t("relview.summary", packages=len(g.packages), links=len(g.links),
                               others=len(g.others), orphans=len(self._model.orphans)))
        tok = theme.tokens()
        if plan.is_empty:
            self.pending.setText(t("relview.summary.pending_none"))
            self.pending.setStyleSheet(f"color:{tok.text_muted};")
        else:
            self.pending.setText(t("relview.summary.pending", added=len(plan.added),
                                   removed=len(plan.removed), modified=len(plan.modified)))
            self.pending.setStyleSheet(f"color:{tok.info_fg}; font-weight:bold;")
        self.setWindowTitle(t("relview.title") + (" *" if sess.dirty else ""))

    def changeEvent(self, event):
        if event.type() == QEvent.Type.ApplicationPaletteChange and hasattr(self, "tree"):
            self._update_ui()
            self.tree.viewport().update()
        super().changeEvent(event)

    def refresh_display(self):
        """パッケージ名・バージョンが（詳細パネルや Excel 取り込みで）変わったときの再描画"""
        self.tree.viewport().update()

    # -- 外部（メイン画面）との連携 ---------------------------------------------

    def confirm_discard(self) -> bool:
        """未適用の変更があれば、破棄してよいか確認する。True = 続行してよい"""
        if not self._session.dirty:
            return True
        reply = QMessageBox.question(self, t("relview.title"), t("relview.discard.external"),
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                     QMessageBox.StandardButton.No)
        return reply == QMessageBox.StandardButton.Yes

    def reload(self):
        """SBOM が変わったあとに、現在の SBOM から作り直す（未適用の変更は破棄される）"""
        root = self._root()
        if root is None:
            self.force_close()
            return
        self._available = self._available_types(root)
        self._view_types = [ty for ty in self._view_types if ty in self._available] or \
                           ([ty for ty in DEFAULT_VIEW_TYPES if ty in self._available] or self._available[:1])
        self._build_types_menu()
        self._fill_new_type_combo()
        self._session = EditSession(build_graph(root, self._view_types))
        self._refresh()

    def force_close(self):
        self._force = True
        self.close()

    # -- 関係タイプの切り替え ---------------------------------------------------

    def _on_view_types_toggled(self, _checked=False):
        chosen = [ty for ty in self._available if self._type_actions[ty].isChecked()]
        if not chosen:                                       # 0 個にはしない
            self._set_type_checks(self._view_types)
            return
        if chosen == self._view_types:
            return
        if self._session.dirty:
            reply = QMessageBox.question(self, t("relview.title"), t("relview.viewtypes.discard"),
                                         QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                         QMessageBox.StandardButton.No)
            if reply != QMessageBox.StandardButton.Yes:
                self._set_type_checks(self._view_types)
                return
        self._view_types = chosen
        self._fill_new_type_combo()
        self._session = EditSession(build_graph(self._root(), self._view_types))
        self._refresh()

    def _set_type_checks(self, types: List[str]):
        for ty, act in self._type_actions.items():
            act.blockSignals(True)
            act.setChecked(ty in types)
            act.blockSignals(False)

    # -- ドロップの判定・実行 ---------------------------------------------------

    def _reason_text(self, chk) -> str:
        return t(chk.reason, **chk.params) if chk.reason else ""

    def _evaluate_drop(self, sources: List[RelNode], target: Optional[RelNode], copy: bool) -> Verdict:
        g = self._session.graph
        if target is not None and target.kind in ("cycle", "root"):
            return Verdict(False, "")
        if target is not None and target.kind == "group":
            if copy:
                return Verdict(False, t("relview.err.copy_to_orphans"))
            n = sum(1 for s in sources if g.parents(s.pid))
            if not n:
                return Verdict(False, t("relview.err.no_parent_links"))
            return Verdict(True, t("relview.drop.to_orphans", n=n))

        mode = "copy" if copy else "move"
        ok, ng, first = 0, 0, ""
        for s in sources[:MAX_EVAL_SOURCES]:
            via = g.links.get(s.link.key) if s.link is not None else None
            if s.link is not None and via is None:
                reason = t("relview.err.stale")
            elif target is None:
                if copy:
                    reason = t("relview.err.copy_to_root")
                elif via is None:
                    reason = t("relview.err.already_root")
                else:
                    reason = ""
            else:
                rel_type = via.rel_type if via is not None else self._new_type()
                chk = check_drop(g, s.pid, target.pid, rel_type, via, mode)
                reason = "" if chk.ok else self._reason_text(chk)
            if reason:
                ng += 1
                first = first or reason
            else:
                ok += 1
        if ok == 0:
            return Verdict(False, first)
        if ng:
            return Verdict(True, t("relview.drop.partial", ok=ok, ng=ng, reason=first))
        if target is None:
            return Verdict(True, t("relview.drop.to_root", n=ok))
        return Verdict(True, t("relview.drop.ok_copy" if copy else "relview.drop.ok_move", n=ok))

    def _on_drag_hint(self, text: str, ok: bool):
        tok = theme.tokens()
        self.status.setStyleSheet(f"color:{tok.success_fg if ok else tok.danger_fg};" if text else "")
        self.status.setText(text)

    def _perform_drop(self, sources: List[RelNode], target: Optional[RelNode], copy: bool):
        sess = self._session
        extra = []
        if target is not None and target.kind in ("cycle", "root"):
            return
        self.status.setStyleSheet("")

        if target is not None and target.kind == "group":
            if copy:
                self.status.setText(t("relview.err.copy_to_orphans"))
                return
            pids = list(dict.fromkeys(s.pid for s in sources if sess.graph.parents(s.pid)))
            if not pids:
                self.status.setText(t("relview.err.no_parent_links"))
                return
            reply = QMessageBox.question(self, t("relview.title"), t("relview.confirm.orphans", n=len(pids)),
                                         QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                         QMessageBox.StandardButton.No)
            if reply != QMessageBox.StandardButton.Yes:
                return
            with sess.group():
                for pid in pids:
                    sess.remove_parent_links(pid)
            self.status.setText(t("relview.result.done", done=len(pids), failed=0))
            self._refresh()
            return

        mode = "copy" if copy else "move"
        done, failed, first = 0, 0, ""
        with sess.group():
            for s in sources:
                new_parent = target.pid if target is not None else None
                chk = sess.drop(s.pid, new_parent, mode, s.link, self._new_type())
                if chk.ok:
                    done += 1
                else:
                    failed += 1
                    first = first or f"{s.pid}: {self._reason_text(chk)}"
        if target is not None and done:
            extra.append(self._model.path_of(target))          # 移動先を開いて、結果が見えるようにする
        msg = t("relview.result.done", done=done, failed=failed)
        self.status.setText(msg + (f"  {first}" if first else ""))
        if done:
            self._refresh(extra)

    # -- 操作 -------------------------------------------------------------------

    def _undo(self):
        if self._session.undo():
            self._refresh()

    def _redo(self):
        if self._session.redo():
            self._refresh()

    def _revert_all(self):
        if not self._session.dirty:
            return
        reply = QMessageBox.question(self, t("relview.title"), t("relview.revert.confirm"),
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                     QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            return
        while self._session.undo():
            pass
        self._refresh()

    def _delete_selected(self):
        nodes = [n for n in self.tree.selected_nodes() if n.kind == "package" and n.link is not None]
        if not nodes:
            return
        with self._session.group():
            for n in nodes:
                self._session.remove_link(n.link)
        self._refresh()

    def _context_menu(self, pos):
        idx = self.tree.indexAt(pos)
        if not idx.isValid():
            return
        node: RelNode = idx.internalPointer()
        if node.kind == "group":
            return
        selected = [n for n in self.tree.selected_nodes() if n.kind in ("package", "cycle")]
        nodes = selected if node in selected else [node]
        g = self._session.graph
        menu = QMenu(self)

        linked = [n for n in nodes if n.link is not None]
        if linked:
            sub = menu.addMenu(t("relview.menu.change_type"))
            for ty in sorted(g.view_types):
                act = sub.addAction(ty)
                act.setEnabled(any(n.link.rel_type != ty for n in linked))
                act.triggered.connect(lambda _c=False, new=ty: self._change_type(linked, new))
            act = menu.addAction(t("relview.menu.remove_link"))
            act.triggered.connect(lambda: self._remove_links(linked))
        if any(n.link is not None and n.link.key in self._cyc_keys() for n in nodes):
            act = menu.addAction(t("relview.menu.cut_cycle"))
            cyc_links = [n for n in nodes if n.link is not None and n.link.key in self._cyc_keys()]
            act.triggered.connect(lambda: self._remove_links(cyc_links))
        pk = [n for n in nodes if n.kind == "package" and (g.parents(n.pid) or g.children(n.pid))]
        if pk:
            act = menu.addAction(t("relview.menu.remove_all"))
            act.triggered.connect(lambda: self._remove_all(pk))
        menu.addSeparator()
        act = menu.addAction(t("relview.menu.copy_id"))
        act.triggered.connect(lambda: QApplication.clipboard().setText("\n".join(dict.fromkeys(n.pid for n in nodes))))
        act = menu.addAction(t("relview.menu.jump"))
        act.triggered.connect(lambda: self._jump_main(node.pid))
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _cyc_keys(self):
        return self._model._cyc

    def _change_type(self, nodes: List[RelNode], new_type: str):
        done, first = 0, ""
        with self._session.group():
            for n in nodes:
                if n.link is None or n.link.rel_type == new_type:
                    continue
                chk = self._session.change_type(n.link, new_type)
                if chk.ok:
                    done += 1
                else:
                    first = first or self._reason_text(chk)
        self.status.setText(t("relview.result.done", done=done, failed=0) + (f"  {first}" if first else ""))
        if done:
            self._refresh()

    def _remove_links(self, nodes: List[RelNode]):
        with self._session.group():
            for n in nodes:
                if n.link is not None:
                    self._session.remove_link(n.link)
        self._refresh()

    def _remove_all(self, nodes: List[RelNode]):
        with self._session.group():
            for n in dict.fromkeys(nodes):
                self._session.remove_all_links(n.pid)
        self._refresh()

    def _jump_main(self, pid: str):
        node = self._session.graph.packages.get(pid)
        ok = node is not None and self._jump_cb(node)
        self.status.setText(t("relview.status.jumped") if ok else t("relview.status.jump_missing"))

    # -- 選択・検索 -------------------------------------------------------------

    def _on_current_changed(self, current, _previous):
        node = self._model.node_of(current) if current.isValid() else None
        self._model.set_highlight(node.pid if node is not None and node.kind in ("package", "cycle") else None)

    def _show_cycles(self):
        cycles = self._model.cycles
        if not cycles:
            QMessageBox.information(self, t("relview.cycles.title"), t("relview.cycles.none"))
            return
        dlg = CycleListDialog(cycles, self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.chosen:
            self._reveal(dlg.chosen[0])

    def _reveal(self, pid: str) -> bool:
        path = find_display_path(self._session.graph, pid, self._model.roots)
        if not path:
            return False
        idx = self._model.find_path(path)
        if not idx.isValid():
            return False
        p = idx.parent()
        while p.isValid():
            self.tree.expand(p)
            p = p.parent()
        self.tree.setCurrentIndex(idx)
        self.tree.scrollTo(idx, QAbstractItemView.ScrollHint.PositionAtCenter)
        return True

    def _on_search_changed(self, text: str):
        words = text.lower().split()
        g = self._session.graph
        self._hits = []
        if words:
            for pid in g.order:
                props = g.packages[pid].properties
                hay = f"{props.get('name', '')} {pid}".lower()
                if all(w in hay for w in words):
                    self._hits.append(pid)
        self._hit_pos = -1
        self.search_label.setText(t("relview.search.count", n=len(self._hits)) if words else "")

    def _find(self, step: int):
        if not self._hits:
            if self.search.text().strip():
                self.search_label.setText(t("relview.search.none"))
            return
        self._hit_pos = (self._hit_pos + step) % len(self._hits)
        self._reveal(self._hits[self._hit_pos])
        self.search_label.setText(t("relview.search.pos", i=self._hit_pos + 1, n=len(self._hits)))

    # -- 適用・閉じる -----------------------------------------------------------

    def _confirm_apply(self, plan: RelPlan) -> bool:
        """適用前の確認（差分サマリと、循環が残っているときの警告）。テストでは差し替える。"""
        text = t("relview.apply.confirm", added=len(plan.added), removed=len(plan.removed),
                 modified=len(plan.modified))
        n_cycles = len(self._model.cycles)
        if n_cycles:
            text += "\n\n" + t("relview.apply.cycles_warn", n=n_cycles)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning if n_cycles else QMessageBox.Icon.Question)
        box.setWindowTitle(t("relview.apply.title"))
        box.setText(text)
        btn_ok = box.addButton(t("relview.apply.btn"), QMessageBox.ButtonRole.AcceptRole)
        btn_cancel = box.addButton(t("relview.btn.cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_cancel)
        box.setEscapeButton(btn_cancel)
        box.exec()
        return box.clickedButton() is btn_ok

    def _apply(self) -> bool:
        """SBOM に反映する。反映した（または反映するものが無かった）ら True"""
        plan: RelPlan = self._session.build_plan()
        if plan.is_empty:
            self.status.setText(t("relview.apply.nothing"))
            return True
        if not self._confirm_apply(plan):
            return False

        res: Optional[ApplyResult] = self._apply_cb(plan)
        if res is None:
            return False
        self._session = EditSession(build_graph(self._root(), self._view_types))     # 履歴は破棄し、現在の SBOM を基準にする
        self._refresh()
        if res.skipped:
            QMessageBox.warning(self, t("relview.apply.title"), t("relview.apply.skipped", n=len(res.skipped)))
        self.status.setText(t("relview.apply.done", added=len(res.added), removed=len(res.removed),
                              modified=len(res.modified)))
        return True

    def _confirm_close(self) -> bool:
        """閉じてよいか。未適用の変更があれば「適用して閉じる / 破棄して閉じる / キャンセル」を選ばせる。"""
        if self._force or not self._session.dirty:
            return True
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(t("relview.title"))
        box.setText(t("relview.close.text"))
        btn_apply = box.addButton(t("relview.close.apply"), QMessageBox.ButtonRole.AcceptRole)
        btn_discard = box.addButton(t("relview.close.discard"), QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(t("relview.btn.cancel"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is btn_apply:
            return self._apply()
        return clicked is btn_discard

    def closeEvent(self, event):
        if not self._confirm_close():
            event.ignore()
            return
        # 親の closeEvent を必ず呼ぶ。QDialog はここで reject() し、finished を出す
        # （メイン画面が「閉じた」ことを知る手がかり。呼ばないと、削除済みのウィンドウを参照し続ける）
        super().closeEvent(event)
