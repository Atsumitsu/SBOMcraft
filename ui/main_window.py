# ui/main_window.py
# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 XZ Manj

import os
import sys
import html
import traceback
from PySide6.QtCore import QThread, Slot, QModelIndex, Qt, QSettings, QEvent, QTimer, QSize, QUrl   # QUrl を追加
from PySide6.QtGui import QStandardItemModel, QStandardItem, QIcon, QActionGroup, QDesktopServices, QTextCursor   # 2つ追加
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QTreeView, QTextEdit, QSplitter,
    QVBoxLayout, QHBoxLayout, QLabel, QHeaderView,
    QStatusBar, QFileDialog, QMessageBox, QApplication, QDialog, QToolButton, QMenu,
    QProgressDialog
)



from core import i18n
from core.i18n import t
from core.parser import ParseWorker, SBOMNode
from core.serializer import build_spdx_document, validate_spdx_document, write_json_atomic
from ui.detail_panel import DetailPanel
from ui.dialogs import AboutDialog
from ui.spdx3_dialog import Spdx3ExportDialog
from core.spdx3_exporter import convert_node_to_spdx3
from core.converter import SPDXToCycloneDXConverter
from core.validator_worker import ValidationWorker
from core.license_manager import SPDXLicenseManager
from ui.settings_dialog import SettingsDialog
from ui.license_check_dialog import LicenseCheckDialog
from core import VERSION
from core.excel_io import export_packages, apply_changes
from core.excel_worker import ExcelImportWorker
from ui.excel_import_dialog import ExcelImportPreviewDialog
from core.comparer import ALL_GROUPS, MatchKey
from core.compare_apply import adopt_new_side
from core.drop_plan import DropKind, plan_drop
from core.compare_worker import CompareWorker
from ui.compare_dialog import SbomCompareDialog
from ui.compare_setup_dialog import CompareSetupDialog
from ui.relationship_dialog import RelationshipDialog
from core.relationship_edit import apply_plan as apply_relationship_plan
from ui import theme
from ui.widgets import ISSUE_ROLE, TreeIssueDelegate, strip_leading_emoji
import time
from datetime import datetime
import tempfile

REPORT_AUTO_OPEN_ALWAYS = False

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("SBOMcraft")
        self.settings = QSettings("MyCompany", "SBOMViewer")
        self.last_dir = self.settings.value("last_directory", "")
        self.current_root_node = None
        self.current_file_path = ""
        self._modified = False  # 未保存の編集があるか
        self._edit_revision = 0  # 編集のたびに増える通し番号（古い Excel の取り込み検知用）
        self._excel_busy = False  # Excel 取り込み中か
        self._excel_progress = None
        self._parse_busy = False  # SBOM の読み込み（パース）中か
        self._after_open = None  # 読み込み成功後に実行する処理（D&D の 2 ファイル自動比較で使う）
        self._drag_plan = None  # ドラッグ中の判定結果（DragMove のたびにファイルを調べ直さないため）
        self._compare_busy = False  # SBOM 比較の実行中か
        self._compare_progress = None
        self._compare_dialogs = []  # 開いている比較ウィンドウ（参照を保持する）
        self._rel_dialog = None  # Relationship 編集ウィンドウ（同時に 1 つだけ開く）
        self._compare_mode = self._load_compare_mode()
        self._compare_groups = self._load_compare_groups()
        self.validation_worker = None
        self._val_started_at = None   # 検証開始の日時（表示用）
        self._val_t0 = 0.0            # 検証開始の perf_counter（所要時間用）

        # SPDX ライセンスマネージャーの初期化（ローカルキャッシュの読み込み）
        self.license_manager = SPDXLicenseManager()

        self.init_ui()

        # ドラッグ＆ドロップ: 入力欄などが先にドロップを受けてパスを書き込まないよう、アプリ全体のフィルターで先に処理する
        self.setAcceptDrops(True)
        for w in self.findChildren(QWidget):          # 入力欄などが先にドロップを受けて、パスを書き込まないようにする
            w.setAcceptDrops(False)
        QApplication.instance().installEventFilter(self)
        self._warn_if_elevated()
        self.restore_window_state()

    # ------------------------------------------------------------------
    # コンソール（ログ）出力。色はテーマに追従し、文言は t() で翻訳する
    # ------------------------------------------------------------------
    _LOG_TAGS = {"info": "[INFO]", "success": "[SUCCESS]", "warn": "[WARN]", "error": "[ERROR]"}

    def _log_html(self, level: str, body_html: str, gap: bool = False):
        """level: info / success / warn / error / muted。body_html は呼び出し側でエスケープ済みの HTML。"""
        tok = theme.tokens()
        color = {"info": tok.info_fg, "success": tok.success_fg, "warn": tok.warning_fg,
                 "error": tok.danger_fg, "muted": tok.text_muted}[level]
        tag = self._LOG_TAGS.get(level)
        head = f"<b>{tag}</b> " if tag else ""
        self.compliance_report.append(("<br>" if gap else "") + f"<font color='{color}'>{head}{body_html}</font>")

    def _log(self, level: str, key: str, /, *, gap: bool = False, **params):
        self._log_html(level, html.escape(t(key, **params)), gap)

    def _log_plain(self, key: str, /, **params):
        self.compliance_report.append(html.escape(t(key, **params)))

    def _warn_box(self, key: str, /, **params):
        QMessageBox.warning(self, t("main.dlg.warning"), t(key, **params))

    def init_ui(self):
        self._menu_buttons = []      # テーマ切替時にアイコンを塗り直すために保持
        # -------------------------------------------------------------
        # 1. メニューバーの構築
        # -------------------------------------------------------------
        menu_toolbar = self.addToolBar("MenuToolbar")
        menu_toolbar.setMovable(False)
        menu_toolbar.setIconSize(QSize(16, 16))
        menu_toolbar.setObjectName("MenuToolbar")

        # ボタンとメニューをまとめて生成するヘルパー関数
        def add_menu_button(title: str, icon_filename: str, menu: QMenu) -> QToolButton:
            btn = QToolButton(self)
            btn.setText(title)
            icon_path = os.path.join("icons", icon_filename)
            if os.path.exists(icon_path):
                btn.setIcon(theme.icon(icon_filename) or QIcon(icon_path))
            btn.setMenu(menu)
            btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            menu_toolbar.addWidget(btn)
            self._menu_buttons.append((btn, icon_filename))
            return btn

        # --- File メニュー ---
        file_menu = QMenu(self)

        open_icon = theme.icon("book-open.svg") or QIcon(os.path.join("icons", "book-open.svg"))
        open_action = file_menu.addAction(open_icon, t("main.menu.open"))
        open_action.setShortcut("Ctrl+O")
        open_action.triggered.connect(self.open_file)

        file_menu.addSeparator()
        save_action = file_menu.addAction(t("main.menu.save"))
        save_action.setShortcut("Ctrl+S")
        save_action.triggered.connect(self.save_file)

        save_as_action = file_menu.addAction(t("main.menu.save_as"))
        save_as_action.setShortcut("Ctrl+Shift+S")
        save_as_action.triggered.connect(self.save_file_as)

        # --- Excel 連携（Packages の一括編集） ---
        file_menu.addSeparator()
        excel_menu = file_menu.addMenu(t("main.menu.excel"))
        self.act_excel_export = excel_menu.addAction(t("main.menu.excel_export"))
        self.act_excel_export.triggered.connect(self.export_packages_to_excel)
        self.act_excel_import = excel_menu.addAction(t("main.menu.excel_import"))
        self.act_excel_import.triggered.connect(self.import_packages_from_excel)

        # --- SBOM の比較 ---
        file_menu.addSeparator()
        self.act_compare = file_menu.addAction(t("main.menu.compare"))
        self.act_compare.triggered.connect(self.compare_with_another_sbom)
        self.act_compare_saved = file_menu.addAction(t("main.menu.compare_saved"))
        self.act_compare_saved.triggered.connect(self.compare_with_saved_file)

        # --- Relationship の編集（専用ウィンドウ） ---
        file_menu.addSeparator()
        self.act_relationship = file_menu.addAction(t("relview.menu.open"))
        self.act_relationship.triggered.connect(self.open_relationship_editor)

        file_menu.addSeparator()

        theme_menu = file_menu.addMenu(t("main.menu.theme"))
        theme_group = QActionGroup(self)
        theme_group.setExclusive(True)
        for mode_key, label_key in (("auto", "main.theme.auto"), ("light", "main.theme.light"),
                                    ("dark", "main.theme.dark")):
            act = theme_menu.addAction(t(label_key))
            act.setCheckable(True)
            act.setChecked(theme.mode() == mode_key)
            theme_group.addAction(act)
            act.triggered.connect(lambda _checked=False, m=mode_key: self._set_theme_mode(m))

        # 言語（変更は再起動後に反映）
        lang_menu = file_menu.addMenu(t("menu.language"))
        lang_group = QActionGroup(self)
        lang_group.setExclusive(True)
        current_setting = str(self.settings.value("language", "auto"))
        for code, label in [("auto", t("menu.language.auto"))] + i18n.available_languages():
            act = lang_menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(current_setting == code)
            lang_group.addAction(act)
            act.triggered.connect(lambda _checked=False, c=code: self._set_language(c))

        file_menu.addSeparator()

        settings_action = file_menu.addAction(t("main.menu.preferences"))
        settings_action.setShortcut("Ctrl+,")
        settings_action.triggered.connect(self.show_settings_dialog)

        exit_action = file_menu.addAction(t("main.menu.exit"))
        exit_action.setShortcut("Alt+F4")
        exit_action.triggered.connect(self.close)

        add_menu_button("  " + t("main.menu.file_button"), "folder.svg", file_menu)

        # --- 2. Validation メニュー ---
        validation_menu = QMenu(self)
        self.act_license_check = validation_menu.addAction(t("main.menu.license_check"))
        self.act_license_check.triggered.connect(self.open_license_check_dialog)

        validation_menu.addSeparator()

        cisa_menu = validation_menu.addMenu(t("main.menu.cisa"))
        self.act_cisa_custom = cisa_menu.addAction(t("main.menu.cisa_custom"))
        self.act_cisa_custom.triggered.connect(lambda: self.trigger_validation("CISA2026"))

        add_menu_button("  " + t("main.menu.validation_button"), "text-search.svg", validation_menu)

        # --- 3. Converter メニュー ---
        converter_menu = QMenu(self)
        self.action_export_spdx3ld = converter_menu.addAction(t("main.menu.export_spdx3"))
        self.action_export_cdx = converter_menu.addAction(t("main.menu.export_cdx"))
        self.action_export_spdx3ld.triggered.connect(self.on_export_spdx3_triggered)
        self.action_export_cdx.triggered.connect(self.export_to_cyclonedx)

        self.action_export_cdx.setEnabled(False)
        self.action_export_spdx3ld.setEnabled(False)
        self.set_validation_menu_enabled(False)

        add_menu_button("  " + t("main.menu.converter_button"), "refresh-cw.svg", converter_menu)

        # --- 4. Help メニュー ---
        help_menu = QMenu(self)
        about_action = help_menu.addAction(t("main.menu.about"))
        about_action.triggered.connect(self.show_about_dialog)

        add_menu_button("  " + t("main.menu.help_button"), "file-question-mark.svg", help_menu)

        # -------------------------------------------------------------
        # 2. メインレイアウト（スプリッター構造）
        # -------------------------------------------------------------
        self.vertical_splitter = QSplitter(Qt.Orientation.Vertical)
        self.vertical_splitter.setObjectName("vertical_splitter")

        self.main_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.main_splitter.setObjectName("main_splitter")

        # 左ペイン：ツリービュー
        self.tree_view = QTreeView()
        self.tree_view.setObjectName("tree_view")

        self.tree_view.setItemDelegate(TreeIssueDelegate(self.tree_view))
        self.tree_view.setIndentation(18)
        self.tree_view.setUniformRowHeights(True)
        self.tree_view.setIconSize(QSize(16, 16))

        # ツリービュー専用のキープレスイベントを動的にオーバーライド
        def custom_tree_key_press(event):
            text = event.text()
            if text and len(text) == 1:
                char = self._normalize_search_char(text)
                if char and self.jump_to_node_starting_with(char):
                    event.accept()
                    return
            QTreeView.keyPressEvent(self.tree_view, event)

        self.tree_view.keyPressEvent = custom_tree_key_press

        self.tree_model = QStandardItemModel()
        self.tree_model.setHorizontalHeaderLabels([t("main.tree.name"), t("main.tree.spdxid")])
        self.tree_view.setModel(self.tree_model)
        self.main_splitter.addWidget(self.tree_view)

        # 右ペイン：詳細パネル
        self.detail_panel = DetailPanel()
        self.detail_panel.node_updated.connect(self.on_detail_node_updated)
        self.main_splitter.addWidget(self.detail_panel)
        self.main_splitter.setSizes([450, 750])

        self.vertical_splitter.addWidget(self.main_splitter)

        # 下段ペイン：コンソール
        compliance_container = QWidget()
        compliance_layout = QVBoxLayout(compliance_container)
        compliance_layout.setContentsMargins(2, 2, 2, 0)

        header_layout = QHBoxLayout()
        header_layout.setContentsMargins(2, 0, 0, 0)
        header_layout.setSpacing(6)

        icon_label = QLabel()
        icon_path = os.path.join("icons", "monitor.svg")
        if os.path.exists(icon_path):
            icon_label.setPixmap((theme.icon("monitor.svg") or QIcon(icon_path)).pixmap(16, 16))
        header_layout.addWidget(icon_label)

        my_label = QLabel(t("main.console.title"))
        my_label.setProperty("role", "section")
        header_layout.addWidget(my_label)
        header_layout.addStretch()

        compliance_layout.addLayout(header_layout)

        self.compliance_report = QTextEdit()
        self.compliance_report.setReadOnly(True)
        self.compliance_report.setPlaceholderText(t("main.console.placeholder"))
        compliance_layout.addWidget(self.compliance_report)

        self.vertical_splitter.addWidget(compliance_container)
        self.vertical_splitter.setSizes([600, 200])

        self.setCentralWidget(self.vertical_splitter)

        # イベント接続
        self.tree_view.clicked.connect(self.on_tree_item_clicked)

        # ステータスバー
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.setMinimumHeight(28)
        self.status_bar.showMessage(t("main.status.ready"))

    def set_validation_menu_enabled(self, enabled: bool):
        """メニューの有効・無効を一括切り替え"""
        self.act_license_check.setEnabled(enabled)
        self.act_cisa_custom.setEnabled(enabled)
        self.action_export_cdx.setEnabled(enabled)
        self.action_export_spdx3ld.setEnabled(enabled)
        self.act_excel_export.setEnabled(enabled)
        self.act_excel_import.setEnabled(enabled)
        self.act_compare.setEnabled(enabled)
        self.act_relationship.setEnabled(enabled)
        self._refresh_compare_saved_action()

    def _refresh_compare_saved_action(self):
        """『保存前の変更を確認』は、未保存の編集があり、ディスク上に元ファイルがあるときだけ有効にする"""
        if not hasattr(self, "act_compare_saved"):
            return
        self.act_compare_saved.setEnabled(
            self.act_compare.isEnabled() and self._modified
            and bool(self.current_file_path) and os.path.isfile(self.current_file_path)
        )

    # ------------------------------------------------------------------
    # 検証（Validation）
    # ------------------------------------------------------------------
    def trigger_validation(self, profile: str):
        """メニューが選ばれた時の統合窓口（10MBチェックと警告を行う）"""
        if not self.current_file_path:
            return

        file_size = os.path.getsize(self.current_file_path) if os.path.isfile(self.current_file_path) else 0
        limit_10mb = 10 * 1024 * 1024

        # 10MBを超える場合の警告チェック処理
        if file_size > limit_10mb:
            size_mb = file_size / (1024 * 1024)
            reply = QMessageBox.question(
                self,
                t("validation.main.large_title"),
                t("validation.main.large_msg", size=f"{size_mb:.2f}"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
            )
            if reply == QMessageBox.StandardButton.No:
                self._log_plain("validation.main.cancelled")
                return

        self.run_compliance_check(profile)

    def run_compliance_check(self, profile: str):
        if not self.current_file_path:
            return

        self._val_started_at = datetime.now()
        self._val_t0 = time.perf_counter()

        self.compliance_report.clear()
        self._log_plain("validation.main.started", profile=profile)
        self._log_plain("validation.main.start_time",
                        time=self._val_started_at.strftime("%Y-%m-%d %H:%M:%S"))

        self.set_validation_menu_enabled(False)

        sbom_dict = self.build_dict_from_root_node(self.current_root_node)
        self.validation_worker = ValidationWorker(sbom_data=sbom_dict, profile=profile)
        self.validation_worker.progress_status.connect(self.on_validation_progress)
        self.validation_worker.finished_report.connect(self.on_validation_finished)
        self.validation_worker.start()
        
    def on_validation_progress(self, message: str):
        """ワーカーから進捗状況（ログ）が送られてくる度にコンソールにリアルタイム追記"""
        self.compliance_report.append(html.escape(message))
        self.compliance_report.ensureCursorVisible()
        self.status_bar.showMessage(message)

    @Slot(dict)
    def _save_and_open_full_report(self, result: dict) -> str:
        """全件の HTML を一時フォルダに書き出してブラウザで開く。成功したらファイルのパス、失敗したら ''。"""
        page = result.get("report_file_html")
        if not page:
            return ""
        try:
            folder = os.path.join(tempfile.gettempdir(), "sbomcraft_reports")
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, f"validation_{result.get('profile', 'report')}.html")   # 毎回上書き
            with open(path, "w", encoding="utf-8") as f:
                f.write(page)
        except OSError as e:
            self._log("error", "validation.main.report_failed", error=str(e))
            return ""
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(path)):
            self._log("warn", "validation.main.report_failed", error=path)
        return path

    @Slot(dict)
    def on_validation_finished(self, result: dict):
        fmt = "%Y-%m-%d %H:%M:%S"
        check_sec = time.perf_counter() - self._val_t0      # 開始〜検証完了（辞書構築を含む）

        self.status_bar.showMessage(t("validation.main.rendering"))
        self._log_plain("validation.main.rendering")
        QApplication.processEvents()

        # 指摘が上限を超えたときは、全件のレポートをブラウザで開く
        report_path = ""
        if result.get("truncated") or REPORT_AUTO_OPEN_ALWAYS:
            report_path = self._save_and_open_full_report(result)

        # ヘッダーとレポートを1つの HTML にまとめて、1回だけ setHtml する
        # （先に setHtml してから先頭へ insertHtml すると、段落が結合して改行されないため）
        self.compliance_report.setHtml(result["report_html"])
        self._mark_validation_issues(result.get("error_packages", []))
        self.set_validation_menu_enabled(True)

        finished_at = datetime.now()
        total_sec = time.perf_counter() - self._val_t0
        period = t("validation.main.period",
                   start=(self._val_started_at or finished_at).strftime(fmt),
                   end=finished_at.strftime(fmt),
                   sec=f"{total_sec:.2f}",
                   check=f"{check_sec:.2f}",
                   render=f"{total_sec - check_sec:.2f}")
        muted = theme.tokens().text_muted
        header = f"<p style='color:{muted}'>{html.escape(period)}"
        if report_path:
            header += f"<br>{html.escape(t('validation.main.report_file', path=report_path))}"
        header += "</p><hr>"

        # 先頭に挿入し、続けて改行ブロックを入れて既存の内容と分離する
        cursor = self.compliance_report.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.Start)
        cursor.insertHtml(header)
        cursor.insertBlock()
        self.compliance_report.setTextCursor(cursor)
        self.compliance_report.moveCursor(QTextCursor.MoveOperation.Start)
        self.status_bar.showMessage(period)

        worker, self.validation_worker = self.validation_worker, None
        if worker is not None:
            worker.wait()

    def _mark_validation_issues(self, error_packages: list):
        """検証結果をツリーに反映する。行は塗らず、左端の色バーと名前の横のバッジで示す。"""
        root_item = self.tree_model.item(0, 0)
        if root_item is None:
            return
        folder = None
        for row in range(root_item.rowCount()):
            child = root_item.child(row, 0)
            if child is not None and child.data(Qt.ItemDataRole.UserRole) is not None \
                    and child.data(Qt.ItemDataRole.UserRole).node_type == "packages_folder":
                folder = child
                break
        if folder is None:
            return

        issues = {}
        for err in error_packages:
            errs = [e.get("msg", "") for e in err.get("errors", [])]
            warns = [w.get("msg", "") for w in err.get("warnings", [])]
            if errs:
                text = errs[0] + (t("validation.badge.more", n=len(errs) - 1) if len(errs) > 1 else "")
                issues[err["spdx_id"]] = (("error", text), "\n".join(errs + warns))
            else:
                text = (warns[0] if warns else t("validation.badge.warning_only")) \
                    + (t("validation.badge.more", n=len(warns) - 1) if len(warns) > 1 else "")
                issues[err["spdx_id"]] = (("warning", text), "\n".join(warns))

        for row in range(folder.rowCount()):
            item = folder.child(row, 0)
            if item is None:
                continue
            node = item.data(Qt.ItemDataRole.UserRole)
            found = issues.get(node.spdx_id) if node is not None else None
            item.setData(list(found[0]) if found else None, ISSUE_ROLE)
            item.setToolTip(found[1] if found else "")
        self.tree_view.viewport().update()

    # ------------------------------------------------------------------
    # CycloneDX / SPDX 3.0 への変換
    # ------------------------------------------------------------------
    def export_to_cyclonedx(self):
        """現在のSBOMデータをCycloneDX形式に変換して保存する"""
        if not self.current_root_node:
            self._warn_box("main.warn.load_first")
            return

        # 保存先ファイルのデフォルト名を提案（元のファイル名 + _cyclonedx.json）
        default_save_path = os.path.splitext(self.current_file_path)[0] + "_cyclonedx.json"

        output_cdx_path, _ = QFileDialog.getSaveFileName(
            self, t("main.dlg.cdx_save_title"), default_save_path, "JSON Files (*.json);;All Files (*)"
        )

        if not output_cdx_path:
            return  # ユーザーがキャンセルした場合は何もしない

        self._log("info", "main.log.cdx_started", gap=True)
        self._log_html("muted", html.escape(t("main.log.output_to", path=output_cdx_path)))
        self.status_bar.showMessage(t("main.status.cdx_converting"))
        QApplication.processEvents()  # UIを一度更新してメッセージを表示

        try:
            converter = SPDXToCycloneDXConverter()
            cyclonedx_json_str = converter.convert(self.current_root_node)

            with open(output_cdx_path, "w", encoding="utf-8") as f:
                f.write(cyclonedx_json_str)

            self.status_bar.showMessage(t("main.status.cdx_exported", path=output_cdx_path))
            self._log("success", "main.log.cdx_done")
            QMessageBox.information(self, t("main.dlg.success"), t("main.dlg.cdx_done"))

        except Exception as e:
            self.status_bar.showMessage(t("main.status.cdx_failed"))
            self._log("error", "main.log.cdx_failed", error=str(e))
            QMessageBox.critical(self, t("main.dlg.cdx_error_title"), t("main.dlg.cdx_error", error=str(e)))

    def on_export_spdx3_triggered(self):
        """SPDX 3.0 エクスポートダイアログを開き、入力されたメタデータを基に変換・保存を実行する"""
        if not self.current_root_node:
            self._warn_box("main.warn.no_data_to_export")
            return

        # ルートノードの properties から既存メタデータを抽出して辞書を構築
        root_props = getattr(self.current_root_node, "properties", {})
        creation_info = root_props.get("creationInfo", {})
        creators = creation_info.get("creators", [])

        existing_meta = {
            "document_name": root_props.get("name", ""),
            "creators": creators,
            "creator": creators[0] if creators else "",
            "created": creation_info.get("created", ""),
            "comment": root_props.get("comment", "") or creation_info.get("comment", ""),
            # 2.3 には sbomType が無い。空にしておくと、ダイアログが Generation Context（コメント）から決める
            # （"analyzed" を入れると、コメントからの判定が常に上書きされてしまう）
            "sbom_type": self._existing_sbom_type(root_props),
            "data_license": root_props.get("dataLicense", "CC0-1.0"),
            "document_namespace": root_props.get("documentNamespace", ""),
        }

        dialog = Spdx3ExportDialog(existing_meta=existing_meta, parent=self)

        if dialog.exec() == QDialog.DialogCode.Accepted:
            meta_data = dialog.get_input_data()

            default_filename = "sbom_spdx3.jsonld"
            if self.current_file_path:
                base_name = os.path.splitext(os.path.basename(self.current_file_path))[0]
                default_filename = f"{base_name}_spdx3.jsonld"

            file_path, _ = QFileDialog.getSaveFileName(
                self, t("main.dlg.spdx3_save_title"), default_filename, "JSON-LD Files (*.jsonld *.json);;All Files (*)"
            )

            if file_path:
                try:
                    report = convert_node_to_spdx3(self.current_root_node, file_path, meta_data=meta_data)
                    self._log("success", "main.log.spdx3_done", path=file_path)
                    self._log_spdx3_report(report)
                    QMessageBox.information(self, t("main.dlg.success"), t("main.dlg.spdx3_done", path=file_path))
                except Exception as e:
                    self._log("error", "main.log.spdx3_failed", error=str(e))
                    QMessageBox.critical(self, t("main.dlg.error"), t("main.dlg.spdx3_failed", error=str(e)))

    @staticmethod
    def _existing_sbom_type(root_props: dict) -> str:
        """元のデータに sbomType があればその値、無ければ空文字（2.3 には無いのが普通）"""
        value = root_props.get("sbomType", "")
        if isinstance(value, list):
            value = value[0] if value else ""
        return value if isinstance(value, str) else ""

    @staticmethod
    def _top_items(counts: dict, limit: int = 5) -> str:
        """{名前: 件数} を、件数の多い順に「名前×件数」で並べる。limit を超えた分は件数だけ示す"""
        ranked = sorted(counts.items(), key=lambda kv: (-kv[1], str(kv[0])))
        text = ", ".join(f"{name}×{n}" for name, n in ranked[:limit])
        if len(ranked) > limit:
            text += t("main.log.spdx3_more", n=len(ranked) - limit)
        return text

    def _log_spdx3_report(self, report, max_warnings: int = 10):
        """convert_node_to_spdx3() の変換レポート（dict）を、ログ欄に要約して出す"""
        if not isinstance(report, dict):          # 旧版の戻り値（True など）でも落とさない
            return
        self._log("info", "main.log.spdx3_report",
                  packages=report.get("packages", 0), relationships=report.get("relationships", 0),
                  license_relationships=report.get("license_relationships", 0),
                  custom_licenses=report.get("custom_licenses", 0), agents=report.get("agents", 0))
        if report.get("document_id"):
            self._log_html("muted", html.escape(t("main.log.spdx3_document_id", id=report["document_id"])))

        for key, label_key in (("unexported_properties", "main.log.spdx3_unexported_props"),
                               ("unexported_external_refs", "main.log.spdx3_unexported_refs"),
                               ("unexported_nodes", "main.log.spdx3_unexported_nodes"),
                               ("unexported_document_properties", "main.log.spdx3_unexported_doc")):
            counts = report.get(key) or {}
            if counts:
                self._log_html("warn", html.escape(t(label_key, items=self._top_items(counts))))

        warnings = report.get("warnings") or []
        if warnings:
            self._log("warn", "main.log.spdx3_warnings", n=len(warnings))
            for msg in warnings[:max_warnings]:
                self.compliance_report.append(f"&nbsp;&nbsp;・{html.escape(str(msg))}")
            if len(warnings) > max_warnings:
                self.compliance_report.append(
                    "&nbsp;&nbsp;" + html.escape(t("main.log.spdx3_more", n=len(warnings) - max_warnings)))

    # ------------------------------------------------------------------
    # ウィンドウ状態・各種ダイアログ
    # ------------------------------------------------------------------
    def restore_window_state(self):
        geometry = self.settings.value("geometry")
        if geometry:
            self.restoreGeometry(geometry)
        else:
            self.resize(1200, 850)

        splitter_state = self.settings.value("main_splitter_state")
        if splitter_state:
            self.main_splitter.restoreState(splitter_state)

        v_splitter_state = self.settings.value("vertical_splitter_state")
        if v_splitter_state:
            self.vertical_splitter.restoreState(v_splitter_state)

        tree_state = self.settings.value("tree_view_state")
        if tree_state:
            self.tree_view.header().restoreState(tree_state)

    def closeEvent(self, event):
        if not self._maybe_save_changes():
            event.ignore()
            return
        if self._rel_dialog is not None:             # 未適用の確認は _maybe_save_changes で済んでいるので、そのまま閉じる
            self._rel_dialog.force_close()
        for dlg in list(self._compare_dialogs):      # 独立ウィンドウの比較結果も一緒に閉じる
            dlg.close()
        QApplication.instance().removeEventFilter(self)
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("main_splitter_state", self.main_splitter.saveState())
        self.settings.setValue("vertical_splitter_state", self.vertical_splitter.saveState())
        self.settings.setValue("tree_view_state", self.tree_view.header().saveState())
        super().closeEvent(event)

    def show_about_dialog(self):
        dialog = AboutDialog(self)
        dialog.exec()

    def show_settings_dialog(self):
        """設定ダイアログを表示する"""
        dialog = SettingsDialog(license_manager=self.license_manager, parent=self)
        dialog.exec()

    def open_license_check_dialog(self):
        """ライセンスチェック詳細ダイアログを開く"""
        if not self.current_root_node:
            self._warn_box("main.warn.load_sbom_first")
            return

        dialog = LicenseCheckDialog(
            root_node=self.current_root_node,
            license_manager=self.license_manager,
            parent=self
        )
        dialog.exec()

    # ------------------------------------------------------------------
    # ファイルを開く
    # ------------------------------------------------------------------
    def open_file(self):
        if self._is_busy():
            self.status_bar.showMessage(t("main.status.busy_open"), 5000)
            return
        if not self._maybe_save_changes():   # 未保存の編集があれば先に確認
            return
        file_path, _ = QFileDialog.getOpenFileName(
            self, t("main.dlg.open_title"), self.last_dir, "JSON Files (*.json);;All Files (*)"
        )
        if not file_path:
            return
        self._open_path(file_path)

    def _open_path(self, file_path: str, after_open=None):
        """SBOM を読み込む（メニューの Open と D&D の共通処理）。after_open は読み込み成功後に呼ぶ関数。"""
        if self._rel_dialog is not None:             # 別の SBOM に替わるので、Relationship 編集ウィンドウは閉じる
            self._rel_dialog.force_close()
        self._parse_busy = True
        self._after_open = after_open
        self.last_dir = os.path.dirname(file_path)
        self.settings.setValue("last_directory", self.last_dir)
        self.current_file_path = file_path

        self.compliance_report.clear()
        self._log("info", "main.log.open_started")
        self._log_html("muted", f"File: {html.escape(file_path)}<br>")

        self.tree_model.removeRows(0, self.tree_model.rowCount())
        self.detail_panel.clear_display()
        self.set_validation_menu_enabled(False)
        self.current_root_node = None

        # スレッドとワーカーの構築
        self.thread = QThread()
        self.worker = ParseWorker(file_path)
        self.worker.moveToThread(self.thread)

        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self.on_parse_progress)
        self.worker.finished.connect(self.on_parse_success)
        self.worker.error.connect(self.on_parse_error)

        self.worker.finished.connect(self.thread.quit)
        self.worker.finished.connect(self.worker.deleteLater)
        self.thread.finished.connect(self.thread.deleteLater)
        self.worker.error.connect(self.thread.quit)
        self.worker.error.connect(self.worker.deleteLater)

        self.thread.start()

    @Slot(int)
    def on_parse_progress(self, percent: int):
        if percent % 10 == 0 or percent == 99:
            self._log_plain("main.log.parse_progress", pct=percent)
        self.status_bar.showMessage(t("main.status.parsing", pct=percent))

    @Slot(object)
    def on_parse_success(self, root_node: SBOMNode):
        self._parse_busy = False
        if root_node is None:        # キャンセルされた場合（ParseWorker は None を通知する）
            self._after_open = None
            return
        self._log("success", "main.log.parse_done", gap=True)
        self._log_plain("main.log.building_tree")

        QApplication.processEvents()
        self.status_bar.showMessage(t("main.status.building_tree"))
        self.current_root_node = root_node
        self._set_modified(False)
        self._edit_revision = 0

        self.tree_view.setUpdatesEnabled(False)
        self.tree_view.header().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)

        try:
            self.populate_tree(root_node, self.tree_model.invisibleRootItem())
            self.tree_view.expandToDepth(0)
        finally:
            self.tree_view.setUpdatesEnabled(True)
            self.tree_view.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
            self.tree_view.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
            self.tree_view.header().setSectionsMovable(True)
            self.tree_view.setColumnWidth(0, 450)

        self.status_bar.showMessage(t("main.status.loaded", path=self.current_file_path))
        self.set_validation_menu_enabled(True)  # 検証メニューを解禁
        self._log_plain("main.log.tree_done")

        callback, self._after_open = self._after_open, None      # D&D の自動比較など、読み込み後に続けたい処理
        if callback:
            QTimer.singleShot(0, callback)

    @Slot(str)
    def on_parse_error(self, error_msg: str):
        self._parse_busy = False
        self._after_open = None
        self._log("error", "main.log.parse_failed", gap=True, error=error_msg)
        self.status_bar.showMessage(t("main.status.load_error", path=self.current_file_path, error=error_msg))
        QMessageBox.critical(self, t("main.dlg.parser_error_title"), t("main.dlg.parser_error", error=error_msg))

    def populate_tree(self, node: SBOMNode, parent_item: QStandardItem):
        item_name = QStandardItem()
        self._apply_node_appearance(item_name, node)
        item_name.setData(node, Qt.ItemDataRole.UserRole)
        item_name.setEditable(False)  # ダブルクリックでの編集を禁止

        item_id = QStandardItem(node.spdx_id if node.spdx_id else "")
        item_id.setEditable(False)

        parent_item.appendRow([item_name, item_id])

        # ルートノード（document）の直下にあるフォルダ群はソートせず、
        # それ以外のフォルダの中身（末端の項目）を名称（node.name）で昇順ソートする
        if node.node_type == "document":
            children_to_process = node.children
        else:
            children_to_process = sorted(node.children, key=lambda x: x.name.lower())

        for child in children_to_process:
            self.populate_tree(child, item_name)

    _NODE_ICONS = {
        "document": "book-open.svg",
        "document_info": "info.svg",
        "packages_folder": "folder.svg",
        "category_folder": "folder.svg",
        "relations_folder": "folder.svg",
        "package": "package.svg",
        "file": "file-text.svg",
        "relationship": "link.svg",
        "licenses": "scale.svg",
    }

    def _apply_node_appearance(self, item: QStandardItem, node: SBOMNode):
        """アイコンがあれば『アイコン + 絵文字なしの名前』、無ければ従来どおり絵文字付きの名前で表示する"""
        icon = theme.icon(self._NODE_ICONS.get(node.node_type, ""))
        if icon is not None:
            item.setText(strip_leading_emoji(node.name))
            item.setIcon(icon)
        else:
            item.setText(node.name)

    def on_tree_item_clicked(self, index: QModelIndex):
        if not index.parent().isValid():
            # フォルダやドキュメント直下以外をクリックした場合のガード
            if getattr(self.detail_panel, "is_editing", False):
                if not self._check_unsaved_changes():
                    return
            self.detail_panel.clear_display()
            return

        # 現在詳細パネルが編集モード中なら、移動前に確認ダイアログを表示
        if getattr(self.detail_panel, "is_editing", False):
            if not self._check_unsaved_changes():
                return

        model = self.tree_view.model()
        name_index = model.index(index.row(), 0, index.parent())
        item = model.itemFromIndex(name_index)
        if item:
            node = item.data(Qt.ItemDataRole.UserRole)
            if node:
                self.detail_panel.update_display(node)

    def _check_unsaved_changes(self) -> bool:
        """
        編集中に別のノードへ移動しようとした際の確認ダイアログ。
        Returns:
            bool: True = 移動を続行する（保存または破棄）, False = 移動をキャンセルする
        """
        msg_box = QMessageBox(self)
        msg_box.setIcon(QMessageBox.Icon.Question)
        msg_box.setWindowTitle(t("main.dlg.unsaved_title"))
        msg_box.setText(t("main.dlg.editing_text"))

        btn_save = msg_box.addButton(t("main.dlg.save"), QMessageBox.ButtonRole.AcceptRole)
        btn_discard = msg_box.addButton(t("main.dlg.discard"), QMessageBox.ButtonRole.DestructiveRole)
        msg_box.addButton(t("main.dlg.cancel"), QMessageBox.ButtonRole.RejectRole)

        msg_box.exec()

        clicked_button = msg_box.clickedButton()

        if clicked_button == btn_save:
            self.detail_panel.save_edits()          # 保存してから移動を許可
            return True
        elif clicked_button == btn_discard:
            self.detail_panel.reset_edits()         # 変更を破棄して移動を許可
            return True
        else:
            return False                            # キャンセル（移動しない）

    # ------------------------------------------------------------------
    # ツリー内のキー入力ジャンプ
    # ------------------------------------------------------------------
    def keyPressEvent(self, event):
        # 1文字の英数字（あるいは全角英数字）が押されたかを判定
        text = event.text()
        if text and len(text) == 1 and (text.isalnum() or ord(text) > 127):
            search_char = self._normalize_search_char(text)
            if search_char:
                if self.jump_to_node_starting_with(search_char):
                    event.accept()
                    return
        super().keyPressEvent(event)

    def _normalize_search_char(self, char: str) -> str:
        """全角英数字を半角小文字に変換する"""
        code = ord(char)
        if 0xFF21 <= code <= 0xFF3A:  # Ａ-Ｚ
            char = chr(code - 0xFEE0)
        elif 0xFF41 <= code <= 0xFF5A:  # ａ-ｚ
            char = chr(code - 0xFEE0)
        elif 0xFF10 <= code <= 0xFF19:  # ０-９
            char = chr(code - 0xFEE0)
        return char.lower()

    def jump_to_node_starting_with(self, char: str) -> bool:
        """ツリーモデルを走査し、指定された文字で始まるノードへフォーカスを移動する"""
        model = self.tree_model

        def search_items(parent_index: QModelIndex):
            for row in range(model.rowCount(parent_index)):
                index = model.index(row, 0, parent_index)
                item = model.itemFromIndex(index)
                if item:
                    node = item.data(Qt.ItemDataRole.UserRole)
                    if node and node.node_type == "package":
                        node_name = node.name.lower()
                        # 絵文字やスペースを除外して純粋な名称の先頭文字と比較
                        clean_name = "".join([c for c in node_name if c.isalnum()]).lower()
                        if clean_name.startswith(char):
                            return index

                if model.hasChildren(index):
                    found = search_items(index)
                    if found.isValid():
                        return found
            return QModelIndex()

        target_index = search_items(QModelIndex())
        if target_index.isValid():
            self.tree_view.setCurrentIndex(target_index)
            self.tree_view.scrollTo(target_index, QTreeView.ScrollHint.PositionAtCenter)
            self.on_tree_item_clicked(target_index)
            return True
        return False

    def build_dict_from_root_node(self, root_node: SBOMNode) -> dict:
        """メモリ上の root_node ツリーから、現在の編集内容を反映した SPDX 2.3 辞書を再構築する"""
        return build_spdx_document(root_node)

    @Slot(object)
    def on_detail_node_updated(self, updated_node: SBOMNode):
        """DetailPanel でノードが保存・更新されたとき、ツリービュー側の表示を同期させる"""
        if self._rel_dialog is not None:
            self._rel_dialog.refresh_display()
        self._set_modified(True)
        self._edit_revision += 1
        # Document Information の編集内容を DocumentRoot 側の properties にも反映
        # (SPDX3 エクスポート等が root.properties を参照するため)
        if updated_node.node_type == "document_info" and self.current_root_node:
            self.current_root_node.properties.update(updated_node.properties)

        model = self.tree_model

        # 1. 現在選択されているツリーアイテムを直接狙って高速に更新
        current_index = self.tree_view.currentIndex()
        if current_index.isValid():
            name_index = model.index(current_index.row(), 0, current_index.parent())
            item = model.itemFromIndex(name_index)
            if item:
                node = item.data(Qt.ItemDataRole.UserRole)
                if node == updated_node:
                    self._apply_node_appearance(item, updated_node)
                    return

        # 2. フォールバック：ツリー全体を再帰的に走査して該当ノードを更新
        def find_and_update(parent_index: QModelIndex):
            for row in range(model.rowCount(parent_index)):
                index = model.index(row, 0, parent_index)
                item = model.itemFromIndex(index)
                if item:
                    node = item.data(Qt.ItemDataRole.UserRole)
                    if node == updated_node:
                        self._apply_node_appearance(item, updated_node)
                        return True

                if model.hasChildren(index):
                    if find_and_update(index):
                        return True
            return False

        find_and_update(QModelIndex())

    # ------------------------------------------------------------------
    # Excel 連携（Packages の一括編集）
    # ------------------------------------------------------------------
    def export_packages_to_excel(self):
        """全 Packages のスカラー項目と checksums / externalRefs を Excel(.xlsx) に出力する"""
        if not self.current_root_node:
            self._warn_box("main.warn.load_first")
            return
        if not self._commit_pending_edit():      # 編集中の内容を先に確定してから出力する
            return

        base = os.path.splitext(os.path.basename(self.current_file_path))[0] if self.current_file_path else "sbom"
        default = os.path.join(self.last_dir or "", f"{base}.packages.xlsx")
        path, _ = QFileDialog.getSaveFileName(
            self, t("excel.main.export_title"), default, "Excel Workbook (*.xlsx)"
        )
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        self.last_dir = os.path.dirname(path)
        self.settings.setValue("last_directory", self.last_dir)

        error = None
        result = None
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = export_packages(
                self.current_root_node, path,
                app_version=VERSION, edit_revision=self._edit_revision,
            )
        except PermissionError:
            error = t("excel.main.write_denied")
        except Exception as e:
            error = f"{type(e).__name__}: {e}"
        finally:
            QApplication.restoreOverrideCursor()

        if error:
            self._log("error", "excel.main.export_failed_log", gap=True, error=error)
            QMessageBox.critical(self, t("excel.main.export_error_title"), error)
            return
        extra = "".join(t("excel.main.export_extra", sheet=sheet, n=n) for sheet, n in result.list_rows.items())
        self._log("success", "excel.main.export_done", gap=True,
                  count=result.package_count, columns=result.column_count, extra=extra)
        self._log_html("muted", f"File: {html.escape(path)}")
        self.status_bar.showMessage(t("excel.main.status_exported", path=path))

    def import_packages_from_excel(self):
        """編集済みの Excel を読み込み、差分をプレビューしてから SBOM に反映する"""
        if not self.current_root_node:
            self._warn_box("main.warn.load_first")
            return
        if self._excel_busy:
            return
        if not self._commit_pending_edit():
            return

        path, _ = QFileDialog.getOpenFileName(
            self, t("excel.main.import_title"), self.last_dir, "Excel Workbook (*.xlsx)"
        )
        if not path:
            return
        self.last_dir = os.path.dirname(path)
        self.settings.setValue("last_directory", self.last_dir)
        self._excel_import_path = path

        self._excel_busy = True
        self.set_validation_menu_enabled(False)       # 取り込み中は他の操作を止める
        self._log("info", "excel.main.import_started", gap=True)
        self._log_html("muted", f"File: {html.escape(path)}")

        progress = QProgressDialog(t("excel.main.progress_label"), t("excel.main.cancel"), 0, 100, self)
        progress.setWindowTitle(t("excel.main.progress_title"))
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.setValue(0)
        progress.show()
        self._excel_progress = progress

        self.excel_thread = QThread()
        self.excel_worker = ExcelImportWorker(self.current_root_node, path, self._edit_revision)
        self.excel_worker.moveToThread(self.excel_thread)

        self.excel_thread.started.connect(self.excel_worker.run)
        self.excel_worker.progress.connect(self.on_excel_import_progress)
        self.excel_worker.finished.connect(self.on_excel_import_finished)
        self.excel_worker.error.connect(self.on_excel_import_error)
        # run() 実行中はワーカー側のイベントループが回らないため、キャンセルは直接呼び出しで伝える
        progress.canceled.connect(self.excel_worker.cancel, Qt.ConnectionType.DirectConnection)

        self.excel_worker.finished.connect(self.excel_thread.quit)
        self.excel_worker.finished.connect(self.excel_worker.deleteLater)
        self.excel_thread.finished.connect(self.excel_thread.deleteLater)
        self.excel_worker.error.connect(self.excel_thread.quit)
        self.excel_worker.error.connect(self.excel_worker.deleteLater)

        self.excel_thread.start()

    def _finish_excel_import_ui(self):
        """進捗ダイアログを閉じ、メニューを元に戻す"""
        if self._excel_progress is not None:
            try:
                self._excel_progress.canceled.disconnect()   # close() は canceled を発火するため先に切り離す
            except (RuntimeError, TypeError):
                pass
            self._excel_progress.close()
            self._excel_progress.deleteLater()
            self._excel_progress = None
        self._excel_busy = False
        if self.current_root_node:
            self.set_validation_menu_enabled(True)

    @Slot(int)
    def on_excel_import_progress(self, percent: int):
        if self._excel_progress is not None:
            self._excel_progress.setValue(percent)

    @Slot(str)
    def on_excel_import_error(self, error_msg: str):
        self._finish_excel_import_ui()
        self._log("error", "excel.main.import_failed_log", gap=True, error=error_msg)
        self.status_bar.showMessage(t("excel.main.status_import_failed"))
        QMessageBox.critical(self, t("excel.main.import_error_title"), error_msg)

    @Slot(object)
    def on_excel_import_finished(self, plan):
        self._finish_excel_import_ui()
        if plan is None:
            self._log_html("muted", "[INFO] " + html.escape(t("excel.main.cancelled_log")))
            self.status_bar.showMessage(t("excel.main.status_cancelled"))
            return

        dialog = ExcelImportPreviewDialog(plan, os.path.basename(self._excel_import_path), self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            self._log_html("muted", "[INFO] " + html.escape(t("excel.main.aborted_log")))
            return
        self._apply_excel_changes(plan, dialog.selected_changes())

    def _apply_excel_changes(self, plan, selected):
        """プレビューで承認された差分を SBOM（メモリ上のノード）に反映し、画面を同期する"""
        result = apply_changes(selected)

        for node in result.nodes:
            DetailPanel._refresh_node_label(node)
        self._refresh_tree_items(result.nodes)
        if self._rel_dialog is not None:
            self._rel_dialog.refresh_display()

        # 詳細パネルに表示中のノードが変わっていたら再表示
        current = getattr(self.detail_panel, "current_node", None)
        if current is not None and any(current is n for n in result.nodes):
            self.detail_panel.update_display(current)

        if result.applied:
            self._edit_revision += 1
            self._set_modified(True)

        n_list = sum(1 for c in result.applied if c.kind == "list")
        self._log("success", "excel.main.applied_log", gap=True,
                  items=len(result.applied), packages=len(result.nodes), lists=n_list)
        if plan.error_count or plan.warning_count:
            self._log_html("muted", html.escape(
                t("excel.main.check_log", errors=plan.error_count, warnings=plan.warning_count)))
        for ch, reason in result.skipped:
            self._log_html("warn", f"{html.escape(ch.spdx_id)} / {html.escape(ch.field)}: {html.escape(reason)}")
        if result.applied:
            self._log_html("muted", html.escape(t("excel.main.stale_validation")))
        self.status_bar.showMessage(t("excel.main.status_applied", items=len(result.applied)))

    def _refresh_tree_items(self, nodes):
        """指定ノードに対応するツリー項目の表示名だけを更新する（ツリー全体は再構築しない）"""
        targets = {id(n): n for n in nodes}
        if not targets:
            return
        stack = [self.tree_model.invisibleRootItem()]
        while stack and targets:
            parent = stack.pop()
            for row in range(parent.rowCount()):
                item = parent.child(row, 0)
                if item is None:
                    continue
                node = item.data(Qt.ItemDataRole.UserRole)
                if node is not None and id(node) in targets:
                    self._apply_node_appearance(item, node)
                    del targets[id(node)]
                if item.rowCount():
                    stack.append(item)

    # ------------------------------------------------------------------
    # SBOM の比較
    # ------------------------------------------------------------------
    def _load_compare_mode(self) -> MatchKey:
        try:
            return MatchKey(str(self.settings.value("compare_mode", MatchKey.AUTO.value)))
        except ValueError:
            return MatchKey.AUTO

    def _load_compare_groups(self) -> list:
        raw = self.settings.value("compare_groups", None)
        if raw is None:
            return list(ALL_GROUPS)
        if isinstance(raw, str):
            raw = raw.split(",")
        return [g for g in ALL_GROUPS if g in raw]

    def _remember_compare_options(self, mode, groups):
        """比較条件（突合キー・比較する項目）を次回の既定値として保存する"""
        mode = MatchKey(mode)
        self._compare_mode, self._compare_groups = mode, list(groups)
        self.settings.setValue("compare_mode", mode.value)
        self.settings.setValue("compare_groups", ",".join(groups))

    def _compare_precheck(self) -> bool:
        if not self.current_root_node:
            self._warn_box("main.warn.load_first")
            return False
        if self._compare_busy or self._excel_busy:
            return False
        return self._commit_pending_edit()      # 編集中のプロパティがあれば先に保存/破棄を確認

    def _untitled(self) -> str:
        return os.path.basename(self.current_file_path) or t("main.compare.untitled")

    def compare_with_another_sbom(self):
        """現在開いている SBOM（未保存の編集を含む）を基準(A)に、選んだファイル(B)と比較する"""
        if not self._compare_precheck():
            return
        name = self._untitled()
        label_a = self._current_compare_label()
        base_text = (t("main.compare.base_modified", name=name) if self._modified
                     else t("main.compare.base_current", name=name))
        dlg = CompareSetupDialog(self, title=t("main.compare.title_other"), base_text=base_text, ask_target=True,
                                 start_dir=self.last_dir, mode=self._compare_mode, groups=self._compare_groups)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        path, mode, groups = dlg.values()
        self._remember_compare_options(mode, groups)
        self.last_dir = os.path.dirname(path)
        self.settings.setValue("last_directory", self.last_dir)
        self._start_compare(self.current_root_node, label_a, path, os.path.basename(path), mode, groups)

    def compare_with_saved_file(self):
        """ディスク上の元ファイル(A)と、現在の編集内容(B)を比較する（保存前の変更確認）"""
        if not self._compare_precheck():
            return
        path = self.current_file_path
        if not path or not os.path.isfile(path):
            QMessageBox.information(self, t("main.compare.box_title"), t("main.compare.no_saved_file"))
            return
        if not self._modified:
            QMessageBox.information(self, t("main.compare.box_title"), t("main.compare.no_changes"))
            return
        name = os.path.basename(path)
        dlg = CompareSetupDialog(self, title=t("main.compare.title_saved"),
                                 base_text=t("main.compare.base_disk", name=name),
                                 target_text=t("main.compare.target_editing", name=name), ask_target=False,
                                 mode=self._compare_mode, groups=self._compare_groups)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        mode, groups = dlg.match_mode(), dlg.selected_groups()
        self._remember_compare_options(mode, groups)
        self._start_compare(path, t("main.compare.label_disk", name=name),
                            self.current_root_node, t("main.compare.label_editing", name=name), mode, groups)

    def _start_compare(self, source_a, label_a: str, source_b, label_b: str, mode, groups):
        """source は読み込み済みのルートノード、または SBOM JSON のパス。読み込みと比較は別スレッドで行う"""
        self._compare_busy = True
        self.set_validation_menu_enabled(False)       # 比較中は他の操作を止める
        self._log("info", "main.compare.log_started", gap=True)
        self._log_html("muted", html.escape(t("main.compare.log_labels", a=label_a, b=label_b)))

        progress = QProgressDialog(t("main.compare.progress_label"), t("main.dlg.cancel"), 0, 100, self)
        progress.setWindowTitle(t("main.compare.progress_title"))
        progress.setWindowModality(Qt.WindowModality.WindowModal)   # 比較中に編集されないよう、メイン画面の操作を止める
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.setValue(0)
        progress.show()
        self._compare_progress = progress

        self.compare_thread = QThread()
        self.compare_worker = CompareWorker(source_a, label_a, source_b, label_b, mode, groups)
        self.compare_worker.moveToThread(self.compare_thread)

        self.compare_thread.started.connect(self.compare_worker.run)
        self.compare_worker.progress.connect(self.on_compare_progress)
        self.compare_worker.finished.connect(self.on_compare_finished)
        self.compare_worker.error.connect(self.on_compare_error)
        # run() 実行中はワーカー側のイベントループが回らないため、キャンセルは直接呼び出しで伝える
        progress.canceled.connect(self.compare_worker.cancel, Qt.ConnectionType.DirectConnection)

        self.compare_worker.finished.connect(self.compare_thread.quit)
        self.compare_worker.finished.connect(self.compare_worker.deleteLater)
        self.compare_thread.finished.connect(self.compare_thread.deleteLater)
        self.compare_worker.error.connect(self.compare_thread.quit)
        self.compare_worker.error.connect(self.compare_worker.deleteLater)

        self.compare_thread.start()

    def _finish_compare_ui(self):
        """進捗ダイアログを閉じ、メニューを元に戻す"""
        if self._compare_progress is not None:
            try:
                self._compare_progress.canceled.disconnect()   # close() は canceled を発火するため先に切り離す
            except (RuntimeError, TypeError):
                pass
            self._compare_progress.close()
            self._compare_progress.deleteLater()
            self._compare_progress = None
        self._compare_busy = False
        if self.current_root_node:
            self.set_validation_menu_enabled(True)

    @Slot(int)
    def on_compare_progress(self, percent: int):
        if self._compare_progress is not None:
            self._compare_progress.setValue(percent)

    @Slot(str)
    def on_compare_error(self, error_msg: str):
        self._finish_compare_ui()
        self._log("error", "main.compare.log_failed", gap=True, error=error_msg)
        self.status_bar.showMessage(t("main.compare.status_failed"))
        QMessageBox.critical(self, t("compare.ui.error_title"), error_msg)

    @Slot(object)
    def on_compare_finished(self, result):
        self._finish_compare_ui()
        if result is None:
            self._log_html("muted", "[INFO] " + html.escape(t("main.compare.log_cancelled")))
            self.status_bar.showMessage(t("main.compare.log_cancelled"))
            return

        s = result.summary()
        self._log("success", "main.compare.log_done", added=s["added"], removed=s["removed"],
                  changed=s["changed"], unchanged=s["unchanged"])
        self.status_bar.showMessage(t("main.compare.status_done"))

        dlg = SbomCompareDialog(result, self._jump_to_node, start_dir=self.last_dir,
                                options_callback=self._remember_compare_options,
                                adopt_callback=self._adopt_compare_result,
                                can_adopt=self._can_adopt_compare,
                                parent=None)# 独立ウィンドウ（親にすると常にメイン画面の前面に出るため）
        self._compare_dialogs.append(dlg)
        dlg.finished.connect(lambda _code=0, d=dlg: self._forget_compare_dialog(d))
        dlg.show()

    # ------------------------------------------------------------------
    # 比較結果の「新側(B)」を現在の SBOM に反映
    # ------------------------------------------------------------------
    def _can_adopt_compare(self, result) -> bool:
        """メイン画面の SBOM が比較の基準側(A)のときだけ反映できる"""
        return (self.current_root_node is not None and result.root_a is self.current_root_node
                and not self._is_busy())

    @staticmethod
    def _make_node(*, name, node_type, spdx_id, properties):
        node = SBOMNode(name=name, node_type=node_type, spdx_id=spdx_id, properties=properties)
        if node_type == "package":
            DetailPanel._refresh_node_label(node)
        return node

    def _rebuild_tree(self):
        """追加・削除があったときにツリーを作り直す（検証バッジは消えるので、再検証が必要）"""
        self.tree_view.setUpdatesEnabled(False)
        try:
            self.tree_model.removeRows(0, self.tree_model.rowCount())
            self.populate_tree(self.current_root_node, self.tree_model.invisibleRootItem())
            self.tree_view.expandToDepth(0)
        finally:
            self.tree_view.setUpdatesEnabled(True)

    def _adopt_compare_result(self, result, diffs, include_removed):
        if not self._can_adopt_compare(result):
            self._warn_box("adopt.main.unavailable")
            return None
        if not self._commit_pending_edit():          # 編集中の内容を先に確定/破棄
            return None
        if self._rel_dialog is not None and not self._rel_dialog.confirm_discard():
            return None

        res = adopt_new_side(self.current_root_node, diffs, self._make_node, include_removed)

        for node in res.modified:
            DetailPanel._refresh_node_label(node)
        if res.added or res.removed:
            self._rebuild_tree()
        else:
            self._refresh_tree_items(res.modified)

        current = getattr(self.detail_panel, "current_node", None)
        if current is not None:
            if any(current is n for n in res.removed):
                self.detail_panel.clear_display()
            elif any(current is n for n in res.modified):
                self.detail_panel.update_display(current)

        if res.changed:
            self._edit_revision += 1
            self._set_modified(True)

        self._log("success", "adopt.main.log_done", gap=True,
                  modified=len(res.modified), added=len(res.added), removed=len(res.removed))
        if res.removed_relationships:
            self._log_html("muted", html.escape(t("adopt.main.log_rel_removed", n=res.removed_relationships)))
        for note in res.notes:
            self._log_html("warn", html.escape(note))
        for d, reason in res.skipped:
            self._log_html("warn", html.escape(t("adopt.main.log_skipped", name=d.name, reason=reason)))
        if res.changed:
            self._log_html("muted", html.escape(t("excel.main.stale_validation")))
        if self._rel_dialog is not None:             # パッケージの追加・削除で関係が変わるので、作り直す
            self._rel_dialog.reload()
        return res

    # ------------------------------------------------------------------
    # Relationship の編集（専用ウィンドウ）
    # ------------------------------------------------------------------
    def open_relationship_editor(self):
        """Relationship を親→子のツリーで編集するウィンドウを開く（開いていれば前面に出す）"""
        if not self.current_root_node:
            self._warn_box("main.warn.load_first")
            return
        if self._rel_dialog is not None:
            self._rel_dialog.show()
            self._rel_dialog.raise_()
            self._rel_dialog.activateWindow()
            return
        dlg = RelationshipDialog(root_getter=lambda: self.current_root_node,
                                 apply_callback=self._apply_relationship_plan,
                                 jump_callback=self._jump_to_node,
                                 parent=None)             # 独立ウィンドウ（比較ウィンドウと同じ）
        self._rel_dialog = dlg
        dlg.finished.connect(lambda _code=0, d=dlg: self._forget_rel_dialog(d))
        dlg.destroyed.connect(lambda *_, d=dlg: self._forget_rel_dialog(d))      # 保険: 破棄されたら必ず忘れる
        dlg.show()

    def _forget_rel_dialog(self, dlg):
        if self._rel_dialog is dlg:
            self._rel_dialog = None

    def _apply_relationship_plan(self, plan):
        """Relationship 編集ウィンドウの「適用」: 差分を SBOM に反映し、メイン画面を同期する。None=中止"""
        if self._is_busy():
            self._warn_box("relview.main.busy")
            return None
        if not self._commit_pending_edit():
            return None

        res = apply_relationship_plan(self.current_root_node, plan, self._make_node)
        if res.changed:
            self._rebuild_relations_folder(res.created_folder)
            current = getattr(self.detail_panel, "current_node", None)
            if current is not None:
                if any(current is n for n in res.removed):
                    self.detail_panel.clear_display()
                elif any(current is n for n in res.modified):
                    self.detail_panel.update_display(current)
            self._edit_revision += 1
            self._set_modified(True)

        self._log("success", "relview.main.applied_log", gap=True,
                  added=len(res.added), removed=len(res.removed), modified=len(res.modified))
        if res.changed:
            self._log_html("muted", html.escape(t("excel.main.stale_validation")))
        return res

    def _rebuild_relations_folder(self, created: bool):
        """Relationships フォルダの表示だけを作り直す（フォルダを新しく作ったときはツリー全体）"""
        root_item = self.tree_model.item(0, 0)
        if created or root_item is None:
            self._rebuild_tree()
            return
        for row in range(root_item.rowCount()):
            folder_item = root_item.child(row, 0)
            node = folder_item.data(Qt.ItemDataRole.UserRole) if folder_item is not None else None
            if node is not None and node.node_type == "relations_folder":
                self.tree_view.setUpdatesEnabled(False)
                try:
                    folder_item.removeRows(0, folder_item.rowCount())
                    for child in sorted(node.children, key=lambda x: x.name.lower()):
                        self.populate_tree(child, folder_item)
                finally:
                    self.tree_view.setUpdatesEnabled(True)
                return
        self._rebuild_tree()

    def _forget_compare_dialog(self, dlg):
        if dlg in self._compare_dialogs:
            self._compare_dialogs.remove(dlg)

    def _jump_to_node(self, node) -> bool:
        """比較ウィンドウからの依頼: node をメインのツリーで選択する。現在のツリーに無ければ False"""
        if node is None or self.current_root_node is None:
            return False
        model = self.tree_model

        def search(parent_index: QModelIndex) -> QModelIndex:
            for row in range(model.rowCount(parent_index)):
                index = model.index(row, 0, parent_index)
                item = model.itemFromIndex(index)
                if item is not None and item.data(Qt.ItemDataRole.UserRole) is node:
                    return index
                if model.hasChildren(index):
                    found = search(index)
                    if found.isValid():
                        return found
            return QModelIndex()

        index = search(QModelIndex())
        if not index.isValid():
            return False
        parent = index.parent()
        while parent.isValid():
            self.tree_view.expand(parent)
            parent = parent.parent()
        self.tree_view.setCurrentIndex(index)
        self.tree_view.scrollTo(index, QTreeView.ScrollHint.PositionAtCenter)
        self.on_tree_item_clicked(index)
        self.raise_()
        self.activateWindow()
        return True

    # ------------------------------------------------------------------
    # ドラッグ＆ドロップ
    # ------------------------------------------------------------------
    def _is_busy(self) -> bool:
        return self._parse_busy or self._compare_busy or self._excel_busy

    def _current_compare_label(self) -> str:
        name = self._untitled()
        return t("main.compare.label_editing", name=name) if self._modified else name

    def _is_in_main_window(self, obj) -> bool:
        """obj がメイン画面（またはその部品）か。子ダイアログ（確認・進捗など）や別ウィンドウは含めない"""
        if obj is self:
            return True
        if not isinstance(obj, QWidget) or not self.isAncestorOf(obj):
            return False
        return not isinstance(obj.window(), QDialog)

    def eventFilter(self, obj, event):
        et = event.type()
        if (et in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop)
                and self._is_in_main_window(obj)):
            mime = event.mimeData()
            if mime is not None and mime.hasUrls():
                self._safe_drag_event(event, et)
                return True
        return super().eventFilter(obj, event)

    # 標準の受け口。上のフィルターで処理されなかったとき（ドロップ先がメイン画面そのものの場合など）に使われる
    def dragEnterEvent(self, event):
        self._safe_drag_event(event, QEvent.Type.DragEnter)

    def dragMoveEvent(self, event):
        self._safe_drag_event(event, QEvent.Type.DragMove)

    def dropEvent(self, event):
        self._safe_drag_event(event, QEvent.Type.Drop)

    def _safe_drag_event(self, event, et):
        """例外で event が未処理のまま戻ると、原因が分からないまま禁止マークになるため、必ず内容を表示する"""
        try:
            self._on_drag_event(event, et)
        except Exception as e:
            traceback.print_exc()
            event.ignore()
            self.status_bar.showMessage(t("main.drop.error", error=f"{type(e).__name__}: {e}"), 10000)

    def _warn_if_elevated(self):
        """Windows で管理者として実行していると、通常権限のエクスプローラーからはドロップできない（UIPI）"""
        if sys.platform != "win32":
            return
        try:
            import ctypes
            elevated = bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return
        if elevated:
            msg = t("main.drop.elevated")
            self.status_bar.showMessage(msg, 20000)
            self._log_html("warn", html.escape(msg))

    def _on_drag_event(self, event, et):
        if et == QEvent.Type.Drop or et == QEvent.Type.DragEnter or self._drag_plan is None:
            paths = [u.toLocalFile() if u.isLocalFile() else u.toString() for u in event.mimeData().urls()]
            self._drag_plan = plan_drop(paths, has_loaded=self.current_root_node is not None, busy=self._is_busy())
        plan = self._drag_plan

        if plan.kind == DropKind.REJECT:
            event.ignore()
            if et != QEvent.Type.DragMove:
                self.status_bar.showMessage(plan.reason, 5000)
            if et == QEvent.Type.Drop:
                self._drag_plan = None
            return
        event.acceptProposedAction()
        if et == QEvent.Type.Drop:
            self._drag_plan = None
            # ドロップ元（エクスプローラー等）を待たせないよう、ダイアログを伴う処理はイベントの外で実行する
            QTimer.singleShot(0, lambda: self._execute_drop_plan(plan))

    def _execute_drop_plan(self, plan):
        if self._is_busy():
            return
        paths = list(plan.paths)
        if plan.kind == DropKind.OPEN:
            if self._maybe_save_changes():
                self._open_path(paths[0])
        elif plan.kind == DropKind.ASK_OPEN_OR_COMPARE:
            self._ask_open_or_compare(paths[0])
        elif plan.kind == DropKind.COMPARE_TWO:
            self._open_and_compare(paths[0], paths[1])
        elif plan.kind == DropKind.CONFIRM_COMPARE_TWO:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Question)
            box.setWindowTitle(t("main.drop.title"))
            box.setText(t("main.drop.two_files"))
            box.setInformativeText(t("main.drop.two_files_info",
                                     a=os.path.basename(paths[0]), b=os.path.basename(paths[1])))
            btn_ok = box.addButton(t("main.drop.btn_compare"), QMessageBox.ButtonRole.AcceptRole)
            btn_cancel = box.addButton(t("main.dlg.cancel"), QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(btn_ok)
            box.setEscapeButton(btn_cancel)
            box.exec()
            if box.clickedButton() is btn_ok:
                self._open_and_compare(paths[0], paths[1])

    def _ask_open_or_compare(self, path: str):
        """SBOM を開いている状態で 1 ファイルがドロップされたとき: 新規で開くか、比較するかを確認する"""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(t("main.drop.title"))
        box.setText(t("main.drop.one_file", name=os.path.basename(path)))
        box.setInformativeText(t("main.drop.one_file_info"))
        btn_open = box.addButton(t("main.drop.btn_open_new"), QMessageBox.ButtonRole.AcceptRole)
        btn_compare = box.addButton(t("main.drop.btn_compare_current"), QMessageBox.ButtonRole.AcceptRole)
        btn_cancel = box.addButton(t("main.dlg.cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_open)
        box.setEscapeButton(btn_cancel)
        box.exec()
        clicked = box.clickedButton()
        if clicked is btn_open:
            if self._maybe_save_changes():
                self._open_path(path)
        elif clicked is btn_compare:
            if not self._compare_precheck():
                return
            self._start_compare(self.current_root_node, self._current_compare_label(),
                                path, os.path.basename(path), self._compare_mode, self._compare_groups)

    def _open_and_compare(self, first: str, second: str):
        """1 つ目を開き（メイン画面のツリー = A）、読み込み完了後に 2 つ目(B)と前回の条件で自動比較する"""
        if not self._maybe_save_changes():
            return

        def compare_after_open():
            if self.current_root_node is None:       # 読み込みに失敗した場合は比較しない
                return
            self._start_compare(self.current_root_node, os.path.basename(first),
                                second, os.path.basename(second), self._compare_mode, self._compare_groups)

        self._open_path(first, after_open=compare_after_open)

    # ------------------------------------------------------------------
    # 保存処理
    # ------------------------------------------------------------------
    def _set_modified(self, modified: bool):
        self._modified = modified
        self._update_window_title()
        self._refresh_compare_saved_action()

    def _update_window_title(self):
        name = os.path.basename(self.current_file_path) if self.current_file_path else ""
        title = f"SBOMcraft - {name}" if name else "SBOMcraft"
        self.setWindowTitle(f"{title} *" if self._modified else title)

    def _commit_pending_edit(self) -> bool:
        """DetailPanel が編集モードのままなら、保存/破棄/キャンセルを確認する。False=処理を中止"""
        if getattr(self.detail_panel, "is_editing", False):
            return self._check_unsaved_changes()
        return True

    def _maybe_save_changes(self) -> bool:
        """ファイルを閉じる/開き直す前の未保存確認。True=続行 / False=キャンセル"""
        if not self._commit_pending_edit():
            return False
        if self._rel_dialog is not None and not self._rel_dialog.confirm_discard():
            return False
        if not (self._modified and self.current_root_node):
            return True

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(t("main.dlg.unsaved_title"))
        box.setText(t("main.dlg.unsaved_text"))
        btn_save = box.addButton(t("main.dlg.save"), QMessageBox.ButtonRole.AcceptRole)
        btn_discard = box.addButton(t("main.dlg.discard"), QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(t("main.dlg.cancel"), QMessageBox.ButtonRole.RejectRole)
        box.exec()

        clicked = box.clickedButton()
        if clicked == btn_save:
            return self.save_file()      # 保存に失敗/キャンセルしたら False → 閉じない
        return clicked == btn_discard

    def save_file(self) -> bool:
        """現在開いているファイルに上書き保存する。成功したら True"""
        if not self.current_root_node:
            self._warn_box("main.warn.no_data_to_save")
            return False
        if not self._commit_pending_edit():
            return False
        if not self.current_file_path:
            return self.save_file_as()
        return self._write_to_file(self.current_file_path)

    def save_file_as(self) -> bool:
        """ファイルチューザーを開いて別名で保存する。成功したら True"""
        if not self.current_root_node:
            self._warn_box("main.warn.no_data_to_save")
            return False
        if not self._commit_pending_edit():
            return False

        default_path = self.current_file_path or os.path.join(self.last_dir or "", "sbom.spdx.json")
        file_path, _ = QFileDialog.getSaveFileName(
            self, t("main.dlg.save_as_title"), default_path, "SPDX JSON (*.json);;All Files (*)"
        )
        if not file_path:
            return False
        if not os.path.splitext(file_path)[1]:
            file_path += ".json"
        return self._write_to_file(file_path)

    def _write_to_file(self, file_path: str) -> bool:
        """
        編集内容を反映した SPDX 2.3 JSON を file_path にアトミックに書き出す。
        成功したら True。失敗時は元のファイルを壊さず False を返す。
        """
        if not self.current_root_node:
            return False

        error = None
        warnings = []
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            doc = self.build_dict_from_root_node(self.current_root_node)   # ツリー → SPDX 辞書
            warnings = validate_spdx_document(doc)                         # 構造チェック(警告のみ)
            write_json_atomic(file_path, doc, indent=2)                    # 一時ファイル→置換
        except Exception as e:
            error = e
        finally:
            QApplication.restoreOverrideCursor()

        if error is not None:
            self.status_bar.showMessage(t("main.status.save_failed"))
            self._log("error", "main.log.save_failed", error=str(error))
            QMessageBox.critical(self, t("main.dlg.error"), t("main.dlg.save_failed", error=str(error)))
            return False

        # --- 成功時の状態更新 ---
        self.current_file_path = file_path
        self.last_dir = os.path.dirname(file_path)
        self.settings.setValue("last_directory", self.last_dir)
        self._set_modified(False)

        self.status_bar.showMessage(t("main.status.saved", path=file_path))
        self._log("success", "main.log.saved", path=file_path)
        if warnings:
            self._log("warn", "main.log.save_warnings", n=len(warnings))
            for msg in warnings:
                self.compliance_report.append(f"&nbsp;&nbsp;・{html.escape(msg)}")
        return True

    # ------------------------------------------------------------------
    # テーマ・言語
    # ------------------------------------------------------------------
    def _set_theme_mode(self, mode: str):
        theme.apply_theme(QApplication.instance(), mode)
        self.settings.setValue("theme_mode", mode)

    def _set_language(self, code: str):
        """言語の設定を保存する（反映は次回起動時）。案内は新旧どちらの言語でも読めるよう両方で表示する。"""
        if code == str(self.settings.value("language", "auto")):
            return
        self.settings.setValue("language", code)
        new_lang = i18n.normalize_language(code)
        messages = dict.fromkeys([i18n.t_in(new_lang, "menu.language.restart_msg"),
                                  i18n.t_in(i18n.current_language(), "menu.language.restart_msg")])
        QMessageBox.information(self, i18n.t_in(new_lang, "menu.language.restart_title"), "\n\n".join(messages))

    def changeEvent(self, event):
        # テーマ（パレット）が変わったら、色を塗ったアイコンを塗り直す
        if event.type() == QEvent.Type.ApplicationPaletteChange:
            self._refresh_theme_assets()
        super().changeEvent(event)

    def _refresh_theme_assets(self):
        for btn, filename in getattr(self, "_menu_buttons", []):
            ico = theme.icon(filename)
            if ico is not None:
                btn.setIcon(ico)
        model = getattr(self, "tree_model", None)
        if model is None:
            return
        stack = [model.invisibleRootItem()]
        while stack:
            parent = stack.pop()
            for row in range(parent.rowCount()):
                item = parent.child(row, 0)
                if item is None:
                    continue
                node = item.data(Qt.ItemDataRole.UserRole)
                if node is not None:
                    self._apply_node_appearance(item, node)
                if item.rowCount():
                    stack.append(item)


