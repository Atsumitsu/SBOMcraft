# ui/spdx3_dialog.py
# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 XZ Manj

from datetime import datetime, timezone

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QFormLayout, QWidget,
    QLineEdit, QComboBox, QTextEdit, QDialogButtonBox, QLabel, QCheckBox
)

from core import VERSION
from core.i18n import t
from core.spdx3_exporter import parse_created_strict, sbom_type_from_comment
from ui import theme

SBOM_TYPES = ["analyzed", "build", "deployed", "design", "runtime", "source"]   # SPDX 3.0.1 の公式語彙
CREATOR_TYPES = ["Organization", "Person"]   # SBOM の作成者は Person / Organization（Tool は別項目）
UNSPECIFIED_NAMES = {"", "unknown", "noassertion", "none"}

# sbomType の説明（ツールチップの既定文。翻訳は spdx3.sbom_type.<値>.tip で上書きできる）
SBOM_TYPE_TIPS = {
    "design": "Planned software; some components may not exist yet.",
    "source": "Created from the source files, before the build.",
    "build": "Created as part of the build process.",
    "analyzed": "Created by analyzing the built artifacts, after the build.",
    "deployed": "Inventory of the software present on a system.",
    "runtime": "Captured by instrumenting the running system.",
}


def _tr(key: str, default: str) -> str:
    """翻訳キーが無い場合に、キー名ではなく既定文を使う。"""
    value = t(key)
    return default if (not value or value == key) else value


def parse_existing_meta(existing_meta) -> dict:
    """元の SBOM から取得したメタデータを、ダイアログの初期値に変換する（Qt 非依存）。"""
    meta = existing_meta if existing_meta else {}

    # 作成者: Person / Organization のものを使う（Tool は作成者にしない）
    creators = meta.get("creators", [])
    if not isinstance(creators, list):
        creators = []
    creator_str = ""
    for c in creators:
        if isinstance(c, str) and c.strip().startswith(("Organization:", "Person:")):
            creator_str = c.strip()
            break
    if not creator_str:
        raw = meta.get("creator", "")
        if isinstance(raw, str) and not raw.strip().startswith("Tool:"):
            creator_str = raw.strip()

    creator_type = "Organization"
    creator_name = creator_str
    for prefix in CREATOR_TYPES:
        if creator_str.startswith(prefix + ":"):
            creator_type = prefix
            creator_name = creator_str[len(prefix) + 1:].strip()
            break

    # 生成ツール: 入力欄には「Tool:」を付けない名前だけを表示する
    tool_name = meta.get("tool_name", "")
    if not tool_name:
        for c in creators:
            if isinstance(c, str) and c.startswith("Tool:"):
                tool_name = c
                break
    if not tool_name:
        tool_name = f"SBOMcraft-{VERSION}"
    tool_name = tool_name.strip()
    if tool_name.lower().startswith("tool:"):
        tool_name = tool_name[5:].strip()

    # 作成日時
    created_text = str(meta.get("created", "") or "").strip()

    # sbomType: 指定があればそれを使い、無ければ 2.3 のコメントの Generation Context から決める
    comment = meta.get("comment", "") or ""
    explicit = str(meta.get("sbom_type", "") or "").strip().lower()
    derived = sbom_type_from_comment(comment)
    old_ctx = meta.get("generation_context", "")
    old_mapped = "analyzed" if old_ctx == "after build" else old_ctx
    if explicit in SBOM_TYPES:
        sbom_type, sbom_type_known = explicit, True
    elif derived:
        sbom_type, sbom_type_known = derived, True
    elif old_mapped in SBOM_TYPES:
        sbom_type, sbom_type_known = old_mapped, True
    else:
        sbom_type, sbom_type_known = "analyzed", False   # 決められない: 既定値を入れ、赤く強調して選ばせる

    return {
        "doc_name": meta.get("document_name", "SBOM-Document"),
        "creator_type": creator_type,
        "creator_name": creator_name,
        "tool_name": tool_name,
        "created_text": created_text,
        "created_valid": parse_created_strict(created_text) is not None,
        "sbom_type": sbom_type,
        "sbom_type_known": sbom_type_known,
        "data_license": meta.get("data_license", "CC0-1.0"),
        "comment": comment,
        "document_namespace": str(meta.get("document_namespace", "") or "").strip(),
    }


def planned_document_id(document_namespace: str) -> str:
    """3.0.1 の文書 ID。元の documentNamespace がある場合は「<namespace>-specv3/document0」。"""
    ns = (document_namespace or "").strip()
    if ns.startswith(("http://", "https://")):
        return ns.rstrip("#/") + "-specv3/document0"
    return ""


class Spdx3ExportDialog(QDialog):
    def __init__(self, existing_meta: dict = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(t("spdx3.title"))
        self.resize(560, 580)

        self.existing_meta = existing_meta if existing_meta else {}
        self.info = parse_existing_meta(self.existing_meta)
        self.sbom_type_confirmed = self.info["sbom_type_known"]
        self._saved_created_text = self.info["created_text"]

        # 元の SBOM にデータが無い項目の強調表示（テーマに合わせた色）
        tok = theme.tokens()
        self.missing_style = f"background-color: {tok.danger_bg}; color: {tok.danger_fg};"
        self.warn_style = f"color: {tok.danger_fg};"
        # init_ui の途中で setText などによる再描画が走っても、未作成のウィジェットを参照しないようにする
        self._ui_ready = False
        self.init_ui()
        self._ui_ready = True
        self._refresh()

    # ------------------------------------------------------------------ UI
    def init_ui(self):
        info = self.info
        main_layout = QVBoxLayout(self)

        desc_label = QLabel(t("spdx3.desc"))
        desc_label.setWordWrap(True)
        main_layout.addWidget(desc_label)

        form_layout = QFormLayout()

        # 1. ドキュメント名
        self.doc_name_input = QLineEdit()
        self.doc_name_input.setText(info["doc_name"])
        self.doc_name_input.textChanged.connect(self._refresh)
        form_layout.addRow(t("spdx3.doc_name"), self.doc_name_input)

        # 2. 作成者名
        self.creator_input = QLineEdit()
        self.creator_input.setText(info["creator_name"])
        self.creator_input.textChanged.connect(self._refresh)
        form_layout.addRow(t("spdx3.creator_name"), self.creator_input)

        # 3. 作成者タイプ（値は SPDX の語彙なので翻訳しない）
        self.creator_type_combo = QComboBox()
        self.creator_type_combo.addItems(CREATOR_TYPES)
        self.creator_type_combo.setCurrentText(info["creator_type"])
        form_layout.addRow(t("spdx3.creator_type"), self.creator_type_combo)

        # 4. 生成ツール名（「Tool:」は付けない。出力時にコードで付ける）
        self.tool_name_input = QLineEdit()
        self.tool_name_input.setText(info["tool_name"])
        self.tool_name_input.textChanged.connect(self._refresh)
        form_layout.addRow(t("spdx3.tool_name"), self.tool_name_input)

        # 5. 作成日時（元の値を使うか、出力時刻に置き換えるかを選べる）
        self.created_input = QLineEdit()
        self.created_input.setText(info["created_text"])
        self.created_input.setPlaceholderText("YYYY-MM-DDThh:mm:ssZ")
        self.created_input.textChanged.connect(self._refresh)
        self.created_now_check = QCheckBox(
            _tr("spdx3.created_now", "Use the current date/time (export time)"))
        created_box = QWidget()
        created_layout = QVBoxLayout(created_box)
        created_layout.setContentsMargins(0, 0, 0, 0)
        created_layout.addWidget(self.created_input)
        created_layout.addWidget(self.created_now_check)
        form_layout.addRow(t("spdx3.created"), created_box)
        # 元の値が無い、または解析できない場合は、既定で出力時刻にする
        if not info["created_valid"]:
            self.created_now_check.setChecked(True)
            self._apply_created_now(True)
        self.created_now_check.toggled.connect(self._apply_created_now)

        # 6. SBOM Type (sbomType - SPDX 3.0.1 公式語彙)
        self.sbom_type_combo = QComboBox()
        self.sbom_type_combo.addItems(SBOM_TYPES)
        for i, name in enumerate(SBOM_TYPES):
            tip = _tr(f"spdx3.sbom_type.{name}.tip", SBOM_TYPE_TIPS[name])
            self.sbom_type_combo.setItemData(i, tip, Qt.ItemDataRole.ToolTipRole)
        self.sbom_type_combo.setCurrentText(info["sbom_type"])
        self.sbom_type_combo.currentIndexChanged.connect(self._on_sbom_type_changed)
        form_layout.addRow(t("spdx3.sbom_type"), self.sbom_type_combo)

        # 7. データライセンス
        self.license_combo = QComboBox()
        self.license_combo.addItems(["CC0-1.0", "Apache-2.0", "MIT", "NOASSERTION"])
        self.license_combo.setCurrentText(info["data_license"])
        form_layout.addRow(t("spdx3.data_license"), self.license_combo)

        # 8. コメント
        self.comment_input = QTextEdit()
        self.comment_input.setPlainText(info["comment"])
        self.comment_input.setMaximumHeight(70)
        form_layout.addRow(t("spdx3.comment"), self.comment_input)

        # 9. 文書 ID（読み取り専用: 元の documentNamespace + "-specv3/document0"）
        doc_id = planned_document_id(info["document_namespace"])
        self.doc_id_label = QLabel(
            doc_id if doc_id else _tr("spdx3.namespace_generated", "(generated at export)"))
        self.doc_id_label.setWordWrap(True)
        self.doc_id_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        form_layout.addRow(_tr("spdx3.document_id", "Document ID:"), self.doc_id_label)

        main_layout.addLayout(form_layout)

        # 作成者が「不明」のときの警告
        self.creator_warn_label = QLabel(_tr(
            "spdx3.warn_creator_unknown",
            "CISA 2026: the SBOM author must be an identified Person or Organization."))
        self.creator_warn_label.setWordWrap(True)
        self.creator_warn_label.setStyleSheet(self.warn_style)
        main_layout.addWidget(self.creator_warn_label)

        # OK / Cancel の文言は Qt 標準の翻訳（qtbase_ja.qm）で切り替わる
        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        main_layout.addWidget(self.button_box)

    # ------------------------------------------------------------ handlers
    @staticmethod
    def _now_str() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _apply_created_now(self, checked: bool):
        """作成日時を出力時刻にする / 元の値に戻す。"""
        if checked:
            self._saved_created_text = self.created_input.text()
            self.created_input.setText(self._now_str())
            self.created_input.setEnabled(False)
        else:
            self.created_input.setEnabled(True)
            self.created_input.setText(self._saved_created_text)
        self._refresh()

    def _on_sbom_type_changed(self, _index=None):
        self.sbom_type_confirmed = True
        self._refresh()

    def _set_missing(self, widget, missing: bool):
        widget.setStyleSheet(self.missing_style if missing else "")

    def _refresh(self, *_args):
        """必須項目の強調表示と、OK ボタンの有効 / 無効を更新する。"""
        if not self._ui_ready:
            return
        doc_ok = bool(self.doc_name_input.text().strip())
        creator_name = self.creator_input.text().strip()
        creator_ok = bool(creator_name)
        tool_ok = bool(self.tool_name_input.text().strip())
        created_ok = parse_created_strict(self.created_input.text()) is not None

        self._set_missing(self.doc_name_input, not doc_ok)
        self._set_missing(self.creator_input, not creator_ok)
        self._set_missing(self.tool_name_input, not tool_ok)
        self._set_missing(self.created_input, not created_ok)
        # 元の SBOM から決められなかった sbomType は、利用者が選ぶまで強調する
        self._set_missing(self.sbom_type_combo, not self.sbom_type_confirmed)

        # 作成者が「unknown」などの場合は警告する（OK は押せる）
        self.creator_warn_label.setVisible(
            creator_ok and creator_name.lower() in UNSPECIFIED_NAMES)

        ok_button = self.button_box.button(QDialogButtonBox.StandardButton.Ok)
        if ok_button is not None:
            ok_button.setEnabled(doc_ok and creator_ok and tool_ok and created_ok)

    def accept(self):
        # 「出力時刻にする」の場合は、OK を押した時点の時刻にする
        if self.created_now_check.isChecked():
            self.created_input.setText(self._now_str())
        super().accept()

    # --------------------------------------------------------------- result
    def get_input_data(self) -> dict:
        creator_name = self.creator_input.text().strip()
        creator_type = self.creator_type_combo.currentText()
        formatted_creator = f"{creator_type}: {creator_name}" if creator_name else ""

        tool = self.tool_name_input.text().strip()
        if tool.lower().startswith("tool:"):   # 利用者が接頭辞を付けて入力した場合も受け付ける
            tool = tool[5:].strip()
        tool_name = f"Tool: {tool}" if tool else ""

        created_text = self.created_input.text().strip()
        created = parse_created_strict(created_text) or created_text

        return {
            "document_name": self.doc_name_input.text().strip(),
            "document_namespace": self.info["document_namespace"],
            "creators": [c for c in (self.existing_meta.get("creators") or []) if isinstance(c, str)],
            "creator": formatted_creator,
            "creator_name": creator_name,
            "creator_type": creator_type,
            "tool_name": tool_name,
            "created": created,
            "created_source": "export_time" if self.created_now_check.isChecked() else "original",
            "sbom_type": self.sbom_type_combo.currentText(),
            "data_license": self.license_combo.currentText(),
            "comment": self.comment_input.toPlainText().strip()
        }

