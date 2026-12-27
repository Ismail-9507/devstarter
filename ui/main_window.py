from __future__ import annotations

import shlex
import subprocess
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.adapters.base import OSAdapter
from core.adapters.windows import WindowsAdapter
from core.catalog import build_install_plan, load_catalog
from core.detector import get_os_name
from core.models import InstallPlan, SmokeTestResult, StepResult, ToolStatus
from ui.error_parser import explain_error
from ui.worker import DoctorWorker, InstallWorker, ScanWorker

_APP_QSS = """
QMainWindow, QWidget {
    background-color: #0f172a;
    color: #e2e8f0;
    font-size: 13px;
}
QTabWidget::pane {
    border: 1px solid #334155;
    border-radius: 6px;
    background-color: #111827;
}
QTabBar::tab {
    background-color: #1e293b;
    color: #cbd5e1;
    padding: 8px 18px;
    margin-right: 4px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
}
QTabBar::tab:selected {
    background-color: #4f46e5;
    color: #ffffff;
    font-weight: bold;
}
QGroupBox {
    border: 1px solid #334155;
    border-radius: 6px;
    margin-top: 10px;
    padding: 12px;
    font-weight: bold;
    color: #cbd5e1;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
}
QPushButton {
    background-color: #334155;
    color: #f1f5f9;
    border: 1px solid #475569;
    border-radius: 6px;
    padding: 7px 14px;
}
QPushButton:hover:enabled {
    background-color: #475569;
}
QPushButton:disabled {
    background-color: #1e293b;
    color: #64748b;
    border-color: #334155;
}
QPushButton#primaryBtn {
    background-color: #4f46e5;
    border-color: #6366f1;
    color: #ffffff;
    font-weight: bold;
}
QPushButton#primaryBtn:hover:enabled {
    background-color: #6366f1;
}
QPushButton#dangerBtn {
    background-color: #991b1b;
    border-color: #dc2626;
    color: #ffffff;
}
QTableWidget, QPlainTextEdit, QComboBox {
    background-color: #0b1120;
    border: 1px solid #334155;
    border-radius: 6px;
    color: #e2e8f0;
    gridline-color: #1e293b;
}
QHeaderView::section {
    background-color: #1e293b;
    color: #cbd5e1;
    border: none;
    border-bottom: 1px solid #334155;
    padding: 6px;
    font-weight: bold;
}
QProgressBar {
    border: 1px solid #334155;
    border-radius: 6px;
    text-align: center;
    background-color: #0b1120;
    color: #f8fafc;
    height: 20px;
}
QProgressBar::chunk {
    background-color: #4f46e5;
    border-radius: 5px;
}
"""


def _format_cmd(cmd: list[str], os_name: str) -> str:
    if os_name == "windows":
        return subprocess.list2cmdline(cmd)
    return shlex.join(cmd)


def _mono_font(size: int = 10) -> QFont:
    font = QFont("Cascadia Mono")
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setPointSize(size)
    return font


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("DevStarter — Coding Environment Wizard")
        self.setMinimumSize(940, 660)
        self.setStyleSheet(_APP_QSS)

        self.os_name: str = get_os_name()
        self.catalog: dict[str, Any] = load_catalog()
        self.adapter: OSAdapter | None = (
            WindowsAdapter() if self.os_name == "windows" else None
        )

        self._statuses: list[ToolStatus] = []
        self._current_plan: InstallPlan | None = None
        self._run_doctor_after_scan = False
        self._busy = False

        self._scan_worker: ScanWorker | None = None
        self._doctor_worker: DoctorWorker | None = None
        self._install_worker: InstallWorker | None = None

        self._tool_checks: dict[str, QCheckBox] = {}

        self._build_ui()
        self._load_preset_defaults()
        self._start_scan()

    def _build_ui(self) -> None:
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("DevStarter")
        title.setStyleSheet("font-size: 20px; font-weight: bold; color: #f8fafc;")
        subtitle = QLabel(
            f"OS detected: {self.os_name.upper()}  •  Safe Preview-First Installer"
        )
        subtitle.setStyleSheet("color: #94a3b8; font-size: 12px;")
        title_col = QVBoxLayout()
        title_col.addWidget(title)
        title_col.addWidget(subtitle)
        header.addLayout(title_col)
        header.addStretch()
        self.status_banner = QLabel("Ready")
        self.status_banner.setStyleSheet(
            "background-color: #1e293b; border: 1px solid #334155; "
            "border-radius: 6px; padding: 6px 12px; color: #cbd5e1;"
        )
        header.addWidget(self.status_banner)
        layout.addLayout(header)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_scan_tab(), "1. System Check")
        self.tabs.addTab(self._build_preset_tab(), "2. Presets & Tools")
        self.tabs.addTab(self._build_preview_tab(), "3. Dry-Run Preview")
        self.tabs.addTab(self._build_progress_tab(), "4. Progress & Doctor")
        layout.addWidget(self.tabs)

        self.setCentralWidget(root)

    def _build_scan_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        self.scan_table = QTableWidget(0, 5)
        self.scan_table.setHorizontalHeaderLabels(
            ["Tool", "Status", "Version", "Executable Path", "Conflicts / Notes"]
        )
        self.scan_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.scan_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.scan_table.verticalHeader().setVisible(False)
        hdr = self.scan_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.scan_table)

        btn_row = QHBoxLayout()
        self.btn_scan = QPushButton("Scan Again")
        self.btn_scan.clicked.connect(lambda: self._start_scan(run_doctor_after=False))

        self.btn_doctor = QPushButton("Run Doctor Check")
        self.btn_doctor.clicked.connect(self._start_doctor)

        self.btn_fix_path = QPushButton("Fix Python / MSYS2 Order")
        self.btn_fix_path.setEnabled(self.os_name == "windows")
        self.btn_fix_path.clicked.connect(self._on_fix_path_order)

        self.btn_restore = QPushButton("Restore PATH Backup")
        self.btn_restore.setEnabled(self.os_name == "windows")
        self.btn_restore.clicked.connect(self._on_restore_backup)

        self.btn_go_presets = QPushButton("Choose Preset →")
        self.btn_go_presets.setObjectName("primaryBtn")
        self.btn_go_presets.clicked.connect(lambda: self.tabs.setCurrentIndex(1))

        btn_row.addWidget(self.btn_scan)
        btn_row.addWidget(self.btn_doctor)
        btn_row.addWidget(self.btn_fix_path)
        btn_row.addWidget(self.btn_restore)
        btn_row.addStretch()
        btn_row.addWidget(self.btn_go_presets)
        layout.addLayout(btn_row)
        return tab

    def _build_preset_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(12)

        preset_box = QGroupBox("Select a Starter Pack")
        p_layout = QVBoxLayout(preset_box)
        self.preset_combo = QComboBox()
        for preset_id, preset in self.catalog["presets"].items():
            self.preset_combo.addItem(preset["name"], preset_id)
        self.preset_combo.currentIndexChanged.connect(self._load_preset_defaults)
        p_layout.addWidget(self.preset_combo)
        layout.addWidget(preset_box)

        tools_box = QGroupBox("Tools Included")
        t_layout = QVBoxLayout(tools_box)
        for tool_id, tool_cfg in self.catalog["tools"].items():
            cb = QCheckBox(f"{tool_cfg['name']}  ({tool_id})")
            self._tool_checks[tool_id] = cb
            t_layout.addWidget(cb)
        layout.addWidget(tools_box)

        opts_box = QGroupBox("Options")
        o_layout = QVBoxLayout(opts_box)
        self.chk_only_missing = QCheckBox(
            "Skip tools that are already installed cleanly (recommended)"
        )
        self.chk_only_missing.setChecked(True)
        self.chk_extensions = QCheckBox("Install preset VS Code extensions")
        self.chk_extensions.setChecked(True)
        o_layout.addWidget(self.chk_only_missing)
        o_layout.addWidget(self.chk_extensions)
        layout.addWidget(opts_box)

        notes_box = QGroupBox("Preset Notes")
        n_layout = QVBoxLayout(notes_box)
        self.preset_notes = QPlainTextEdit()
        self.preset_notes.setReadOnly(True)
        self.preset_notes.setMaximumHeight(95)
        n_layout.addWidget(self.preset_notes)
        layout.addWidget(notes_box)

        layout.addStretch()

        btn_row = QHBoxLayout()
        btn_back = QPushButton("← Back")
        btn_back.clicked.connect(lambda: self.tabs.setCurrentIndex(0))
        self.btn_preview = QPushButton("Preview Exact Commands →")
        self.btn_preview.setObjectName("primaryBtn")
        self.btn_preview.clicked.connect(self._build_and_show_preview)
        btn_row.addWidget(btn_back)
        btn_row.addStretch()
        btn_row.addWidget(self.btn_preview)
        layout.addLayout(btn_row)
        return tab

    def _build_preview_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        banner = QLabel(
            "No changes have been made yet. Review every command and PATH update below before running."
        )
        banner.setStyleSheet(
            "background-color: #1e293b; border-left: 4px solid #6366f1; "
            "padding: 8px 12px; color: #e2e8f0;"
        )
        layout.addWidget(banner)

        self.preview_text = QPlainTextEdit()
        self.preview_text.setReadOnly(True)
        self.preview_text.setFont(_mono_font(10))
        layout.addWidget(self.preview_text)

        btn_row = QHBoxLayout()
        btn_back = QPushButton("← Back to Presets")
        btn_back.clicked.connect(lambda: self.tabs.setCurrentIndex(1))
        self.btn_run_plan = QPushButton("Run Install Plan")
        self.btn_run_plan.setObjectName("primaryBtn")
        self.btn_run_plan.setEnabled(False)
        self.btn_run_plan.clicked.connect(self._start_install)
        btn_row.addWidget(btn_back)
        btn_row.addStretch()
        btn_row.addWidget(self.btn_run_plan)
        layout.addLayout(btn_row)
        return tab

    def _build_progress_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        self.step_label = QLabel(
            "Idle — run a Doctor check or Install Plan to see progress."
        )
        layout.addWidget(self.step_label)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        layout.addWidget(self.progress_bar)

        log_box = QGroupBox("Live Log Output")
        l_layout = QVBoxLayout(log_box)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setFont(_mono_font(9))
        l_layout.addWidget(self.log_view)
        layout.addWidget(log_box, stretch=3)

        doc_box = QGroupBox("Doctor Smoke-Test Report")
        d_layout = QVBoxLayout(doc_box)
        self.doctor_table = QTableWidget(0, 3)
        self.doctor_table.setHorizontalHeaderLabels(["Tool", "Result", "Details / Tip"])
        self.doctor_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.doctor_table.verticalHeader().setVisible(False)
        dh = self.doctor_table.horizontalHeader()
        dh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        dh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        dh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        d_layout.addWidget(self.doctor_table)
        layout.addWidget(doc_box, stretch=2)

        self.error_tips = QPlainTextEdit()
        self.error_tips.setReadOnly(True)
        self.error_tips.setMaximumHeight(85)
        self.error_tips.setPlaceholderText(
            "Plain-English error tips will appear here if a step fails."
        )
        layout.addWidget(self.error_tips)

        reload_tip = QLabel(
            "Tip: After installing tools or changing PATH, restart VS Code or open a fresh terminal so changes apply."
        )
        reload_tip.setStyleSheet("color: #fbbf24; font-size: 12px;")
        layout.addWidget(reload_tip)

        btn_row = QHBoxLayout()
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.setObjectName("dangerBtn")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._on_cancel)

        btn_copy_log = QPushButton("Copy Log")
        btn_copy_log.clicked.connect(
            lambda: QApplication.clipboard().setText(self.log_view.toPlainText())
        )
        btn_row.addWidget(self.btn_cancel)
        btn_row.addStretch()
        btn_row.addWidget(btn_copy_log)
        layout.addLayout(btn_row)
        return tab

    def _set_busy(self, busy: bool, status_text: str) -> None:
        self._busy = busy
        self.status_banner.setText(status_text)
        self.btn_scan.setEnabled(not busy)
        self.btn_doctor.setEnabled(not busy)
        self.btn_fix_path.setEnabled(not busy and self.os_name == "windows")
        self.btn_restore.setEnabled(not busy and self.os_name == "windows")
        self.btn_preview.setEnabled(not busy)
        self.btn_run_plan.setEnabled(not busy and self._current_plan is not None)
        self.btn_cancel.setEnabled(busy and self._install_worker is not None)

    def _load_preset_defaults(self) -> None:
        preset_id = self.preset_combo.currentData()
        preset = self.catalog["presets"][preset_id]
        included = set(preset["tools"])
        for tool_id, cb in self._tool_checks.items():
            cb.setChecked(tool_id in included)
        notes = preset.get("notes", [])
        self.preset_notes.setPlainText("\n".join(f"• {n}" for n in notes))

    def _build_and_show_preview(self) -> None:
        preset_id = self.preset_combo.currentData()
        selected = [tid for tid, cb in self._tool_checks.items() if cb.isChecked()]
        if not selected and not self.chk_extensions.isChecked():
            QMessageBox.information(
                self, "Nothing Selected", "Select at least one tool or extension."
            )
            return

        if self.chk_only_missing.isChecked() and self._statuses:
            clean_installed = {
                s.tool_id
                for s in self._statuses
                if s.installed and not s.is_broken
            }
            selected = [tid for tid in selected if tid not in clean_installed]

        plan = build_install_plan(
            self.catalog,
            preset_id,
            self.os_name,
            selected_tools=selected,
        )
        if not self.chk_extensions.isChecked():
            plan.vscode_extensions = []

        if not plan.steps and not plan.vscode_extensions:
            QMessageBox.information(
                self,
                "Already Up to Date",
                "All selected tools are already installed cleanly. Uncheck "
                "'Skip tools that are already installed' if you want to reinstall.",
            )
            return

        self._current_plan = plan
        lines: list[str] = [f"Preset: {plan.preset_name}", f"OS    : {self.os_name}", ""]
        if plan.steps:
            lines.append("Commands to run:")
            for idx, step in enumerate(plan.steps, start=1):
                lines.append(f"  {idx}. {step.label}")
                lines.append(f"     $ {_format_cmd(step.command, self.os_name)}")
                if step.env_add_path:
                    lines.append(f"     + User PATH: {', '.join(step.env_add_path)}")
                if step.env_set:
                    pairs = ", ".join(f"{k}={v}" for k, v in step.env_set.items())
                    lines.append(f"     + Env var: {pairs}")
        if plan.vscode_extensions:
            lines.append("")
            lines.append("VS Code extensions to install:")
            for ext in plan.vscode_extensions:
                lines.append(f"  • code --install-extension {ext}")

        self.preview_text.setPlainText("\n".join(lines))
        self.btn_run_plan.setEnabled(not self._busy)
        self.tabs.setCurrentIndex(2)

    def _start_scan(self, *, run_doctor_after: bool = False) -> None:
        if self._busy:
            return
        self._run_doctor_after_scan = run_doctor_after
        self._set_busy(True, "Scanning installed tools...")
        self.progress_bar.setRange(0, 0)
        self._scan_worker = ScanWorker(self.catalog, self.os_name, self)
        self._scan_worker.results_ready.connect(self._on_scan_ready)
        self._scan_worker.failed.connect(self._on_scan_failed)
        self._scan_worker.start()

    def _on_scan_ready(self, statuses: list[ToolStatus]) -> None:
        self._statuses = statuses
        self.scan_table.setRowCount(0)
        for row, st in enumerate(statuses):
            self.scan_table.insertRow(row)
            if st.installed and st.conflict_warning:
                badge, color = "WARN", "#f59e0b"
            elif st.installed:
                badge, color = "OK", "#22c55e"
            elif st.is_broken:
                badge, color = "BROKEN", "#ef4444"
            else:
                badge, color = "MISSING", "#94a3b8"

            badge_item = QTableWidgetItem(badge)
            badge_item.setForeground(QColor(color))
            badge_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            self.scan_table.setItem(row, 0, QTableWidgetItem(st.name))
            self.scan_table.setItem(row, 1, badge_item)
            self.scan_table.setItem(row, 2, QTableWidgetItem(st.version or "-"))
            self.scan_table.setItem(row, 3, QTableWidgetItem(st.executable_path or "-"))
            self.scan_table.setItem(row, 4, QTableWidgetItem(st.conflict_warning or ""))

        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self._set_busy(False, "Scan complete")

        if self._run_doctor_after_scan:
            self._run_doctor_after_scan = False
            self._start_doctor()

    def _on_scan_failed(self, message: str) -> None:
        self.progress_bar.setRange(0, 100)
        self._set_busy(False, "Scan error")
        QMessageBox.critical(self, "Scan Failed", message)

    def _start_doctor(self) -> None:
        if self._busy:
            return
        if not self._statuses:
            self._start_scan(run_doctor_after=True)
            return
        self.tabs.setCurrentIndex(3)
        self.step_label.setText("Running temporary 'Hello World' smoke tests...")
        self._set_busy(True, "Running Doctor...")
        self.progress_bar.setRange(0, 0)
        self._doctor_worker = DoctorWorker(self._statuses, self)
        self._doctor_worker.results_ready.connect(self._on_doctor_ready)
        self._doctor_worker.failed.connect(self._on_doctor_failed)
        self._doctor_worker.start()

    def _on_doctor_ready(self, results: list[SmokeTestResult]) -> None:
        self.doctor_table.setRowCount(0)
        tips: list[str] = []
        for row, res in enumerate(results):
            self.doctor_table.insertRow(row)
            hint = res.error_hint or ""
            is_sac_warn = not res.passed and "4551" in hint
            if res.passed:
                label, color = "PASS", "#22c55e"
                detail = res.output or "OK"
            elif is_sac_warn:
                label, color = "WARN", "#f59e0b"
                detail = f"{res.output} — {hint}"
                tips.append(f"[{res.tool_id}] {explain_error(hint)}")
            else:
                label, color = "FAIL", "#ef4444"
                detail = hint or res.output or "Failed"
                tips.append(f"[{res.tool_id}] {explain_error(detail)}")

            res_item = QTableWidgetItem(label)
            res_item.setForeground(QColor(color))
            res_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            self.doctor_table.setItem(row, 0, QTableWidgetItem(res.tool_id))
            self.doctor_table.setItem(row, 1, res_item)
            self.doctor_table.setItem(row, 2, QTableWidgetItem(detail))

        if tips:
            self.error_tips.setPlainText("\n".join(tips))
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)
        self.step_label.setText("Doctor check complete.")
        self._set_busy(False, "Doctor complete")

    def _on_doctor_failed(self, message: str) -> None:
        self.progress_bar.setRange(0, 100)
        self._set_busy(False, "Doctor error")
        QMessageBox.critical(self, "Doctor Failed", message)

    def _start_install(self) -> None:
        if self._busy or self._current_plan is None:
            return
        self.log_view.clear()
        self.error_tips.clear()
        self.doctor_table.setRowCount(0)
        total = len(self._current_plan.steps) + len(self._current_plan.vscode_extensions)
        self.progress_bar.setRange(0, max(total, 1))
        self.progress_bar.setValue(0)
        self.tabs.setCurrentIndex(3)

        self._install_worker = InstallWorker(
            self._current_plan, self.catalog, self.os_name, self.adapter, self
        )
        self._install_worker.log_line.connect(self.log_view.appendPlainText)
        self._install_worker.step_started.connect(self._on_step_started)
        self._install_worker.finished_results.connect(self._on_install_finished)
        self._set_busy(True, "Installing...")
        self._install_worker.start()

    def _on_step_started(self, current: int, total: int, label: str) -> None:
        self.step_label.setText(f"[{current}/{total}] {label}")
        self.progress_bar.setRange(0, max(total, 1))
        self.progress_bar.setValue(current - 1)

    def _on_install_finished(self, results: list[StepResult]) -> None:
        cancelled = any(r.cancelled for r in results)
        tips: list[str] = []
        for r in results:
            if not r.success and not r.cancelled:
                combined = "\n".join([r.stderr_tail, r.stdout_tail, r.error_hint or ""])
                tips.append(f"[{r.step_label}] {explain_error(combined)}")
        if tips:
            self.error_tips.setPlainText("\n".join(tips))

        self._install_worker = None
        if cancelled:
            self.step_label.setText("Installation cancelled.")
            self._set_busy(False, "Cancelled")
            return

        self.progress_bar.setValue(self.progress_bar.maximum())
        self.step_label.setText("Install finished. Re-scanning and running Doctor...")
        self._set_busy(False, "Install finished")
        self._start_scan(run_doctor_after=True)

    def _on_cancel(self) -> None:
        if self._install_worker is not None:
            self.btn_cancel.setEnabled(False)
            self._install_worker.cancel()

    def _on_fix_path_order(self) -> None:
        if not isinstance(self.adapter, WindowsAdapter):
            return
        res = self.adapter.move_user_path_entry_before(
            "Python312", "msys64", backup=True
        )
        if res.changed:
            QMessageBox.information(self, "PATH Updated", res.message)
            self._start_scan(run_doctor_after=False)
        else:
            QMessageBox.warning(self, "Manual Action Needed", res.message)

    def _on_restore_backup(self) -> None:
        if self.adapter is None:
            return
        backups = self.adapter.list_backups()
        if not backups:
            QMessageBox.information(
                self,
                "No Backups Yet",
                "DevStarter creates a backup automatically before any PATH edit.",
            )
            return
        labels = [p.name for p in backups]
        choice, ok = QInputDialog.getItem(
            self,
            "Restore PATH Backup",
            "Select a snapshot to restore:",
            labels,
            0,
            False,
        )
        if not ok or not choice:
            return
        confirm = QMessageBox.question(
            self,
            "Confirm Restore",
            f"Restore HKCU\\Environment from {choice}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        res = self.adapter.restore_backup(backups[labels.index(choice)])
        QMessageBox.information(self, "Restore Result", res.message)
        self._start_scan(run_doctor_after=False)

    def closeEvent(self, event) -> None:
        if self._install_worker is not None and self._install_worker.isRunning():
            reply = QMessageBox.question(
                self,
                "Install Running",
                "An installation is still running. Cancel it and exit?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self._install_worker.cancel()
            self._install_worker.wait(5000)
        event.accept()