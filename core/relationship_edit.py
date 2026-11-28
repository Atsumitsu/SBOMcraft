# core/relationship_edit.py
# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 XZ Manj
"""
Relationship の編集（Qt 非依存）。

* EditSession: RelGraph の「作業コピー」に対する編集と undo/redo。SBOM のツリーは build_plan() / apply_plan() まで触らない。
* 付け替え（move）は元の relationship ノードを使い回す（comment など UI が扱わないキーは保持される）。
  コピー・新規は新しいノードになる。
* apply_plan(): 差分をツリーに反映する。反映後は build_graph() で作り直し、新しい EditSession を始めること
  （undo 履歴は破棄して、現在の SBOM をベースラインにする）。
* 表示対象外の relationship ノードには触れない。
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from core.relationship_graph import DropCheck, Link, RelGraph, check_drop

NodeFactory = Callable[..., Any]


@dataclass
class Change:
    removed: List[Link] = field(default_factory=list)
    added: List[Link] = field(default_factory=list)


@dataclass
class RelPlan:
    added: List[Link] = field(default_factory=list)       # 新しい relationship
    removed: List[Link] = field(default_factory=list)     # 削除する relationship（元ノード付き）
    modified: List[Link] = field(default_factory=list)    # 元ノードの親・子・型を書き換える

    @property
    def is_empty(self) -> bool:
        return not (self.added or self.removed or self.modified)


@dataclass
class ApplyResult:
    added: List[Any] = field(default_factory=list)
    removed: List[Any] = field(default_factory=list)
    modified: List[Any] = field(default_factory=list)
    skipped: List[Tuple[Link, str]] = field(default_factory=list)      # (リンク, 理由の i18n キー)
    created_folder: bool = False

    @property
    def changed(self) -> bool:
        return bool(self.added or self.removed or self.modified)


# ---------------------------------------------------------------------------
# 編集セッション
# ---------------------------------------------------------------------------

class EditSession:
    def __init__(self, graph: RelGraph):
        self.graph = graph
        self.base: Dict[Any, Link] = dict(graph.links)
        self._undo: List[List[Change]] = []
        self._redo: List[List[Change]] = []
        self._group: Optional[List[Change]] = None

    # -- 履歴 -------------------------------------------------------------------

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    @property
    def dirty(self) -> bool:
        return bool(self._undo)

    def _apply(self, ch: Change) -> None:
        for l in ch.removed:
            self.graph.remove_link(l)
        for l in ch.added:
            self.graph.add_link(l)

    def _revert(self, ch: Change) -> None:
        for l in ch.added:
            self.graph.remove_link(l)
        for l in ch.removed:
            self.graph.add_link(l)

    def _commit(self, ch: Change) -> None:
        self._apply(ch)
        if self._group is not None:
            self._group.append(ch)
        else:
            self._undo.append([ch])
            self._redo.clear()

    @contextmanager
    def group(self) -> Iterator[None]:
        """この中の操作を undo 1 回分にまとめる（複数選択のドラッグなど）。"""
        if self._group is not None:
            yield
            return
        self._group = []
        try:
            yield
        finally:
            steps, self._group = self._group, None
            if steps:
                self._undo.append(steps)
                self._redo.clear()

    def undo(self) -> bool:
        if not self._undo:
            return False
        steps = self._undo.pop()
        for ch in reversed(steps):
            self._revert(ch)
        self._redo.append(steps)
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        steps = self._redo.pop()
        for ch in steps:
            self._apply(ch)
        self._undo.append(steps)
        return True

    # -- 操作 -------------------------------------------------------------------

    def _stored(self, link: Link) -> Optional[Link]:
        return self.graph.links.get(link.key)

    def add_link(self, parent: str, child: str, rel_type: str) -> DropCheck:
        chk = check_drop(self.graph, child, parent, rel_type)
        if chk.ok:
            self._commit(Change(added=[Link.make(parent, child, rel_type)]))
        return chk

    def drop(self, child: str, new_parent: Optional[str], mode: str = "move",
             via: Optional[Link] = None, new_type: str = "DEPENDS_ON") -> DropCheck:
        """ツリー上のドロップ。new_parent=None は最上位（親なし）へ。
        via はドラッグした出現が属する親リンク（最上位の出現なら None）。"""
        stored = self._stored(via) if via is not None else None
        if via is not None and stored is None:
            return DropCheck(False, "relview.err.stale")
        if new_parent is None:
            if mode == "copy":
                return DropCheck(False, "relview.err.copy_to_root")
            if stored is None:
                return DropCheck(False, "relview.err.already_root")
            self._commit(Change(removed=[stored]))
            return DropCheck(True)

        rel_type = stored.rel_type if stored is not None else new_type
        chk = check_drop(self.graph, child, new_parent, rel_type, stored, mode)
        if not chk.ok:
            return chk
        if mode == "move" and stored is not None:
            moved = Link.make(new_parent, child, rel_type, node=stored.node,
                              orig=(stored.orig if stored.node is not None else None))
            self._commit(Change(removed=[stored], added=[moved]))
        else:
            self._commit(Change(added=[Link.make(new_parent, child, rel_type)]))
        return chk

    def remove_link(self, link: Link) -> bool:
        stored = self._stored(link)
        if stored is None:
            return False
        self._commit(Change(removed=[stored]))
        return True

    def remove_parent_links(self, child: str) -> int:
        """child の（表示中の型の）親リンクをすべて外す。"""
        links = list(self.graph.parents(child))
        if links:
            self._commit(Change(removed=links))
        return len(links)

    def remove_all_links(self, pkg: str) -> int:
        """pkg の親リンクと子リンクをすべて外す（自己ループは 1 本として数える）。"""
        links = {l.key: l for l in (*self.graph.parents(pkg), *self.graph.children(pkg))}
        if links:
            self._commit(Change(removed=list(links.values())))
        return len(links)

    def change_type(self, link: Link, new_type: str) -> DropCheck:
        stored = self._stored(link)
        if stored is None:
            return DropCheck(False, "relview.err.stale")
        if new_type not in self.graph.view_types:
            return DropCheck(False, "relview.err.type_not_in_view", {"type": new_type})
        if new_type == stored.rel_type:
            return DropCheck(False, "relview.err.same_parent", {"parent": stored.parent})
        new = Link.make(stored.parent, stored.child, new_type, node=stored.node,
                        orig=(stored.orig if stored.node is not None else None))
        if new.key in self.graph.links:
            return DropCheck(False, "relview.err.duplicate",
                             {"parent": new.parent, "child": new.child, "type": new_type})
        self._commit(Change(removed=[stored], added=[new]))
        return DropCheck(True)

    # -- 差分 -------------------------------------------------------------------

    def build_plan(self) -> RelPlan:
        plan = RelPlan()
        live = set()
        for l in self.graph.links.values():
            if l.node is None:
                plan.added.append(l)
            else:
                live.add(id(l.node))
                if l.orig is not None and l.orig != l.key:
                    plan.modified.append(l)
        plan.removed = [l for l in self.base.values() if id(l.node) not in live]
        return plan


# ---------------------------------------------------------------------------
# SBOM への適用
# ---------------------------------------------------------------------------

def relationship_label(element: str, rel_type: str, related: str) -> str:
    """ツリー上の表示名（core/parser.py・DetailPanel._refresh_node_label と同じ形式）"""
    return f"🔗 {element} ➔ [{rel_type}] ➔ {related}"


def _props_key(node: Any) -> Tuple[str, str, str]:
    p = node.properties if isinstance(node.properties, dict) else {}
    return (str(p.get("spdxElementId") or ""), str(p.get("relationshipType") or ""),
            str(p.get("relatedSpdxElement") or ""))


def _relations_folder(root: Any, make_node: NodeFactory) -> Tuple[Any, bool]:
    for f in root.children:
        if f.node_type == "relations_folder":
            return f, False
    folder = make_node(name="📁 Relationships", node_type="relations_folder", spdx_id="", properties={})
    folder.parent = root
    idx = 0
    for i, f in enumerate(root.children):
        if f.node_type in ("document_info", "packages_folder"):
            idx = i + 1
    root.children.insert(idx, folder)
    return folder, True


def apply_plan(root: Any, plan: RelPlan, make_node: NodeFactory) -> ApplyResult:
    """plan を root（SBOM ツリー）に反映する。UI スレッドから呼ぶこと。
    計画後にノードの中身が変わっていた（詳細パネルで編集された等）ものは触らず skipped に入れる。"""
    res = ApplyResult()

    # 削除
    drop_ids: Dict[int, Any] = {}
    for l in plan.removed:
        if l.node is None:
            continue
        if _props_key(l.node) != (l.orig or l.key):
            res.skipped.append((l, "relview.err.stale"))
            continue
        drop_ids[id(l.node)] = l.node
    if drop_ids:
        found = set()
        for folder in root.children:
            if any(id(c) in drop_ids for c in folder.children):
                kept = []
                for c in folder.children:
                    if id(c) in drop_ids:
                        found.add(id(c))
                        c.parent = None
                    else:
                        kept.append(c)
                folder.children[:] = kept
        res.removed = [n for i, n in drop_ids.items() if i in found]

    # 変更（付け替え・型変更。comment など他のキーは触らない）
    for l in plan.modified:
        node = l.node
        if node is None or _props_key(node) != l.orig:
            res.skipped.append((l, "relview.err.stale"))
            continue
        node.properties["spdxElementId"] = l.element
        node.properties["relationshipType"] = l.rel_type
        node.properties["relatedSpdxElement"] = l.related
        node.name = relationship_label(l.element, l.rel_type, l.related)
        node.spdx_id = f"{l.element}-{l.related}"
        res.modified.append(node)

    # 追加
    if plan.added:
        folder, res.created_folder = _relations_folder(root, make_node)
        for l in plan.added:
            props = {"spdxElementId": l.element, "relationshipType": l.rel_type, "relatedSpdxElement": l.related}
            node = make_node(name=relationship_label(l.element, l.rel_type, l.related), node_type="relationship",
                             spdx_id=f"{l.element}-{l.related}", properties=props)
            node.parent = folder
            folder.children.append(node)
            res.added.append(node)
    return res
