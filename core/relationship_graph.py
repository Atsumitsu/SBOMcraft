# core/relationship_graph.py
# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 XZ Manj
"""
Relationship を「パッケージの親→子グラフ」として扱う（Qt 非依存・標準ライブラリのみ）。

考え方
------
* 表示する関係タイプ（view_types）の relationship だけをグラフの辺（Link）にする。
  既定は DEPENDS_ON のみ。spdxElementId が親、relatedSpdxElement が子。
  逆向きの型（*_DEPENDENCY_OF 等）は PoC では使わない。将来使うときは REVERSED_TYPES に入れる。
* 辺は「パッケージ同士」で「表示中の型」のものだけ。それ以外の relationship は others として
  保持するだけで、いっさい変更しない。
* 再帰は使わない（反復 DFS / BFS / Tarjan）。10 万段の鎖でも RecursionError にならない。
* 判定の失敗理由は i18n キー（REASON_KEYS）で返す。表示側で t() する。
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, Iterator, List, Optional, Set, Tuple

DEFAULT_VIEW_TYPES: Tuple[str, ...] = ("DEPENDS_ON",)
NEW_LINK_TYPES: Tuple[str, ...] = ("DEPENDS_ON", "CONTAINS")      # 「新規リンクの型」の候補
REVERSED_TYPES: frozenset = frozenset()                            # 拡張用: element が子 / related が親になる型

# 判定の失敗理由（locales/*.relview.json に文言を持つ）
REASON_KEYS: Tuple[str, ...] = (
    "relview.err.not_package", "relview.err.self", "relview.err.same_parent", "relview.err.duplicate",
    "relview.err.cycle", "relview.err.type_not_in_view", "relview.err.copy_to_root",
    "relview.err.already_root", "relview.err.stale",
)

LinkKey = Tuple[str, str, str]      # (spdxElementId, relationshipType, relatedSpdxElement)

ORPHAN_KEY = "\x00orphans"           # ツリー上の「関係なし（孤立）」グループを表すキー（経路の先頭に使う）


# ---------------------------------------------------------------------------
# 辺
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Link:
    element: str
    rel_type: str
    related: str
    node: Any = field(default=None, compare=False, hash=False, repr=False)       # 元の relationship ノード（新規は None）
    orig: Optional[LinkKey] = field(default=None, compare=False, hash=False)     # 読み込み時の (element, type, related)

    @property
    def key(self) -> LinkKey:
        return (self.element, self.rel_type, self.related)

    @property
    def parent(self) -> str:
        return self.related if self.rel_type in REVERSED_TYPES else self.element

    @property
    def child(self) -> str:
        return self.element if self.rel_type in REVERSED_TYPES else self.related

    @staticmethod
    def make(parent: str, child: str, rel_type: str, node: Any = None, orig: Optional[LinkKey] = None) -> "Link":
        if rel_type in REVERSED_TYPES:
            return Link(child, rel_type, parent, node, orig)
        return Link(parent, rel_type, child, node, orig)


# ---------------------------------------------------------------------------
# グラフ
# ---------------------------------------------------------------------------

class RelGraph:
    def __init__(self, view_types: Iterable[str] = DEFAULT_VIEW_TYPES):
        self.view_types = frozenset(view_types)
        self.packages: Dict[str, Any] = {}                 # SPDXID → package ノード
        self.order: List[str] = []                         # 元の順序
        self.links: Dict[LinkKey, Link] = {}
        self.children_of: Dict[str, List[Link]] = {}
        self.parents_of: Dict[str, List[Link]] = {}
        self.other_ids: Set[str] = set()                   # 表示外の relationship に登場するパッケージ
        self.others: List[Any] = []                        # 表示対象外の relationship ノード（変更しない）
        self.duplicate_ids: List[str] = []                 # 重複していた SPDXID（先頭だけ採用）
        self.skipped_no_id = 0                             # SPDXID の無いパッケージ数

    # -- 辺の出し入れ（編集セッションからも使う） ----------------------------

    def add_link(self, link: Link) -> bool:
        if link.key in self.links:
            return False
        self.links[link.key] = link
        self.children_of.setdefault(link.parent, []).append(link)
        self.parents_of.setdefault(link.child, []).append(link)
        return True

    def remove_link(self, link: Link) -> Optional[Link]:
        stored = self.links.pop(link.key, None)
        if stored is None:
            return None
        for table, pid in ((self.children_of, stored.parent), (self.parents_of, stored.child)):
            lst = table.get(pid)
            if lst is not None:
                lst.remove(stored)
                if not lst:
                    del table[pid]
        return stored

    # -- 問い合わせ -------------------------------------------------------------

    def is_orphan(self, pid: str) -> bool:
        """どの relationship にも登場しない（表示中の辺も、表示外の関係も無い）パッケージ"""
        return (pid in self.packages and pid not in self.other_ids
                and not self.children_of.get(pid) and not self.parents_of.get(pid))

    def orphans(self) -> List[str]:
        return [p for p in self.order if self.is_orphan(p)]

    def roots(self) -> List[str]:
        """ツリーの最上位。親の無いパッケージ（孤立を除く）。
        循環だけで構成され親が外に無いグループは、到達できなくなるので先頭の 1 つを最上位に足す。"""
        roots = [p for p in self.order if not self.is_orphan(p) and not self.parents_of.get(p)]
        seen: Set[str] = set()

        def mark(start: str) -> None:
            stack = [start]
            while stack:
                v = stack.pop()
                if v in seen:
                    continue
                seen.add(v)
                stack.extend(l.child for l in self.children_of.get(v, ()))

        for r in roots:
            mark(r)
        for p in self.order:
            if p not in seen and not self.is_orphan(p):
                roots.append(p)
                mark(p)
        return roots

    def children(self, pid: str) -> List[Link]:
        return self.children_of.get(pid, [])

    def parents(self, pid: str) -> List[Link]:
        return self.parents_of.get(pid, [])


def _iter_nodes(root_node: Any, node_type: str) -> Iterator[Any]:
    if root_node is None:
        return
    for folder in root_node.children:
        for node in folder.children:
            if node.node_type == node_type:
                yield node


def _str(v: Any) -> str:
    return "" if v is None else str(v)


def build_graph(root_node: Any, view_types: Iterable[str] = DEFAULT_VIEW_TYPES) -> RelGraph:
    """ツリー（SBOMNode / 同じ形のノード）から RelGraph を作る。ツリーは変更しない。"""
    g = RelGraph(view_types)
    for node in _iter_nodes(root_node, "package"):
        props = node.properties if isinstance(node.properties, dict) else {}
        pid = _str(props.get("SPDXID") or getattr(node, "spdx_id", ""))
        if not pid:
            g.skipped_no_id += 1
            continue
        if pid in g.packages:
            g.duplicate_ids.append(pid)
            continue
        g.packages[pid] = node
        g.order.append(pid)

    for node in _iter_nodes(root_node, "relationship"):
        props = node.properties if isinstance(node.properties, dict) else {}
        el, ty, rl = (_str(props.get("spdxElementId")), _str(props.get("relationshipType")),
                      _str(props.get("relatedSpdxElement")))
        link = Link(el, ty, rl, node, (el, ty, rl))
        usable = (ty in g.view_types and link.parent in g.packages and link.child in g.packages)
        if usable and g.add_link(link):
            continue
        # 表示外の型・パッケージ以外・dangling・既に同じ辺がある重複 → 変更せずに保持するだけ
        g.others.append(node)
        for pid in (el, rl):
            if pid in g.packages:
                g.other_ids.add(pid)
    return g


# ---------------------------------------------------------------------------
# 循環
# ---------------------------------------------------------------------------

def _sccs(g: RelGraph) -> List[List[str]]:
    """強連結成分（Tarjan・反復版）。"""
    index: Dict[str, int] = {}
    low: Dict[str, int] = {}
    on_stack: Set[str] = set()
    stack: List[str] = []
    result: List[List[str]] = []
    counter = 0
    for start in g.order:
        if start in index:
            continue
        work: List[Tuple[str, int]] = [(start, 0)]
        while work:
            v, i = work.pop()
            if v not in index:
                index[v] = low[v] = counter
                counter += 1
                stack.append(v)
                on_stack.add(v)
            kids = g.children_of.get(v, ())
            descended = False
            while i < len(kids):
                w = kids[i].child
                i += 1
                if w not in index:
                    work.append((v, i))
                    work.append((w, 0))
                    descended = True
                    break
                if w in on_stack:
                    low[v] = min(low[v], index[w])
            if descended:
                continue
            if low[v] == index[v]:
                comp: List[str] = []
                while True:
                    w = stack.pop()
                    on_stack.discard(w)
                    comp.append(w)
                    if w == v:
                        break
                result.append(comp)
            if work:
                u = work[-1][0]
                low[u] = min(low[u], low[v])
    return result


def _cyclic_sccs(g: RelGraph) -> List[List[str]]:
    out = []
    for comp in _sccs(g):
        if len(comp) > 1 or any(l.child == comp[0] for l in g.children_of.get(comp[0], ())):
            out.append(comp)
    return out


def _shortest_cycle(g: RelGraph, comp: List[str]) -> List[str]:
    """成分の中で、先頭（元の順序で最初）のパッケージを通る最短の循環。[A, B, C] は A→B→C→A。"""
    members = set(comp)
    pos = {p: i for i, p in enumerate(g.order)}
    start = min(comp, key=lambda p: pos.get(p, 0))
    prev: Dict[str, Optional[str]] = {start: None}
    dq = deque([start])
    while dq:
        v = dq.popleft()
        for l in g.children_of.get(v, ()):
            w = l.child
            if w not in members:
                continue
            if w == start:
                path = [v]
                while prev[path[-1]] is not None:
                    path.append(prev[path[-1]])         # type: ignore[arg-type]
                path.reverse()
                return path
            if w not in prev:
                prev[w] = v
                dq.append(w)
    return [start]


def find_cycles(g: RelGraph) -> List[List[str]]:
    """循環を 1 つの強連結成分につき 1 件返す（自己ループ含む）。各件は閉じる点を繰り返さない並び。"""
    cycles = [_shortest_cycle(g, comp) for comp in _cyclic_sccs(g)]
    pos = {p: i for i, p in enumerate(g.order)}
    cycles.sort(key=lambda c: min(pos.get(p, 0) for p in c))
    return cycles


def cyclic_link_keys(g: RelGraph) -> Set[LinkKey]:
    """循環に含まれる辺（両端が同じ強連結成分にある辺）"""
    keys: Set[LinkKey] = set()
    for comp in _cyclic_sccs(g):
        members = set(comp)
        for p in comp:
            for l in g.children_of.get(p, ()):
                if l.child in members:
                    keys.add(l.key)
    return keys


def format_cycle(path: List[str]) -> str:
    return " → ".join(path + [path[0]]) if path else ""


def _find_path(g: RelGraph, src: str, dst: str) -> Optional[List[str]]:
    """src から dst へ子方向にたどる最短経路（両端を含む）。無ければ None。"""
    if src == dst:
        return [src]
    prev: Dict[str, Optional[str]] = {src: None}
    dq = deque([src])
    while dq:
        v = dq.popleft()
        for l in g.children_of.get(v, ()):
            w = l.child
            if w in prev:
                continue
            prev[w] = v
            if w == dst:
                path = [w]
                while prev[path[-1]] is not None:
                    path.append(prev[path[-1]])         # type: ignore[arg-type]
                path.reverse()
                return path
            dq.append(w)
    return None


def would_create_cycle(g: RelGraph, new_parent: str, child: str) -> Optional[List[str]]:
    """new_parent → child の辺を足すと循環になるか。なるなら循環（[new_parent, child, ..., 閉じる前]）を返す。"""
    if new_parent == child:
        return [new_parent]
    path = _find_path(g, child, new_parent)
    if path is None:
        return None
    return [new_parent] + path[:-1]


# ---------------------------------------------------------------------------
# ドロップの可否
# ---------------------------------------------------------------------------

@dataclass
class DropCheck:
    ok: bool
    reason: str = ""                                    # 失敗理由の i18n キー（ok なら ""）
    params: Dict[str, Any] = field(default_factory=dict)
    cycle: Optional[List[str]] = None


def check_drop(g: RelGraph, child: str, new_parent: str, rel_type: str,
               via: Optional[Link] = None, mode: str = "move") -> DropCheck:
    """child を new_parent の下に置けるか（mode: "move" / "copy"。via はドラッグした出現の元リンク）。"""
    if child not in g.packages or new_parent not in g.packages:
        return DropCheck(False, "relview.err.not_package")
    if child == new_parent:
        return DropCheck(False, "relview.err.self", {"name": child})
    if rel_type not in g.view_types:
        return DropCheck(False, "relview.err.type_not_in_view", {"type": rel_type})
    if mode == "move" and via is not None and via.parent == new_parent:
        return DropCheck(False, "relview.err.same_parent", {"parent": new_parent})
    if Link.make(new_parent, child, rel_type).key in g.links:
        return DropCheck(False, "relview.err.duplicate", {"parent": new_parent, "child": child, "type": rel_type})
    cyc = would_create_cycle(g, new_parent, child)
    if cyc is not None:
        return DropCheck(False, "relview.err.cycle", {"path": format_cycle(cyc)}, cyc)
    return DropCheck(True)


def find_display_path(g: RelGraph, pid: str, roots: Optional[Iterable[str]] = None) -> List[str]:
    """ツリーでの表示位置。最上位から pid までの SPDXID の並び（孤立は [ORPHAN_KEY, pid]、見つからなければ []）。
    親をたどる最短経路なので、同じパッケージが祖先に重なることはない。"""
    if pid not in g.packages:
        return []
    if g.is_orphan(pid):
        return [ORPHAN_KEY, pid]
    root_set = set(roots) if roots is not None else set(g.roots())
    prev: Dict[str, Optional[str]] = {pid: None}
    dq = deque([pid])
    while dq:
        v = dq.popleft()
        if v in root_set:
            path = [v]
            while prev[path[-1]] is not None:
                path.append(prev[path[-1]])             # type: ignore[arg-type]
            return path
        for l in g.parents_of.get(v, ()):
            if l.parent not in prev:
                prev[l.parent] = v
                dq.append(l.parent)
    return []
