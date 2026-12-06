#!/usr/bin/env python3

import sys
import json
from pathlib import Path

from PyQt6.QtCore import Qt, QSize
from PyQt6.QtGui import (
    QFont,
    QKeySequence,
    QShortcut,
    QColor,
)
from PyQt6.QtWidgets import (
    QApplication,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextEdit,
    QTabWidget,
    QFrame,
)


# ==========================================================
# CONFIGURATION
# ==========================================================

APP_NAME = "GLASS NOTEPAD"

DATA_DIR = Path.home() / ".local/share/glass-notepad"
DATA_FILE = DATA_DIR / "notes.json"

WINDOW_WIDTH = 480
WINDOW_HEIGHT = 540

BACKGROUND = "rgba(15, 15, 18, 235)"
PANEL = "rgba(255, 255, 255, 8)"
BORDER = "rgba(255, 255, 255, 35)"

TEXT = "#F5F5F5"
MUTED = "#85858F"
ACCENT = "#DC143C"


# ==========================================================
# MAIN APPLICATION
# ==========================================================

class GlassNotepad(QWidget):

    def __init__(self):
        super().__init__()

        self.notes = []

        self.load_notes()
        self.init_window()
        self.build_ui()
        self.setup_shortcuts()

    # ------------------------------------------------------
    # WINDOW
    # ------------------------------------------------------

    def init_window(self):

        self.setWindowTitle(APP_NAME)

        self.setFixedSize(
            WINDOW_WIDTH,
            WINDOW_HEIGHT
        )

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )

        self.setAttribute(
            Qt.WidgetAttribute.WA_TranslucentBackground
        )

        self.setStyleSheet(f"""
            QWidget {{
                color: {TEXT};
                font-family: "Inter", "Sans";
            }}
        """)

    # ------------------------------------------------------
    # USER INTERFACE
    # ------------------------------------------------------

    def build_ui(self):

        self.root = QVBoxLayout(self)

        self.root.setContentsMargins(1, 1, 1, 1)
        self.root.setSpacing(0)

        # Main glass container

        self.container = QFrame()

        self.container.setObjectName("glassContainer")

        self.container.setStyleSheet(f"""
            QFrame#glassContainer {{
                background-color: {BACKGROUND};
                border: 1px solid {BORDER};
                border-radius: 16px;
            }}
        """)

        self.container_layout = QVBoxLayout(
            self.container
        )

        self.container_layout.setContentsMargins(
            18, 14, 18, 18
        )

        self.container_layout.setSpacing(12)

        self.root.addWidget(self.container)

        self.build_header()
        self.build_tabs()
        self.build_footer()

    # ------------------------------------------------------
    # HEADER
    # ------------------------------------------------------

    def build_header(self):

        header = QHBoxLayout()

        header.setSpacing(10)

        self.title = QLabel("SCRATCHPAD")

        self.title.setFont(
            QFont("Inter", 10, QFont.Weight.Bold)
        )

        self.title.setStyleSheet(f"""
            color: {TEXT};
            letter-spacing: 3px;
            background: transparent;
        """)

        header.addWidget(self.title)

        header.addStretch()

        # New note button

        self.add_button = QPushButton("+")

        self.add_button.setFixedSize(32, 32)

        self.add_button.setCursor(
            Qt.CursorShape.PointingHandCursor
        )

        self.add_button.clicked.connect(
            self.new_note
        )

        self.add_button.setStyleSheet(f"""
            QPushButton {{
                background: {PANEL};
                color: {TEXT};
                border: 1px solid {BORDER};
                border-radius: 8px;
                font-size: 20px;
            }}

            QPushButton:hover {{
                background: rgba(220, 20, 60, 45);
                border: 1px solid {ACCENT};
                color: {ACCENT};
            }}
        """)

        header.addWidget(self.add_button)

        # Delete note button

        self.delete_button = QPushButton("×")

        self.delete_button.setFixedSize(32, 32)

        self.delete_button.setCursor(
            Qt.CursorShape.PointingHandCursor
        )

        self.delete_button.clicked.connect(
            self.delete_note
        )

        self.delete_button.setStyleSheet(f"""
            QPushButton {{
                background: {PANEL};
                color: {MUTED};
                border: 1px solid {BORDER};
                border-radius: 8px;
                font-size: 21px;
            }}

            QPushButton:hover {{
                background: rgba(220, 20, 60, 45);
                color: {ACCENT};
                border: 1px solid {ACCENT};
            }}
        """)

        header.addWidget(self.delete_button)

        self.container_layout.addLayout(header)

        # Divider

        divider = QFrame()

        divider.setFixedHeight(1)

        divider.setStyleSheet(
            f"background: {BORDER}; border: none;"
        )

        self.container_layout.addWidget(divider)

    # ------------------------------------------------------
    # TABS
    # ------------------------------------------------------

    def build_tabs(self):

        self.tabs = QTabWidget()

        self.tabs.setDocumentMode(True)

        self.tabs.setMovable(True)

        self.tabs.setStyleSheet(f"""
            QTabWidget::pane {{
                border: none;
                background: transparent;
                top: -1px;
            }}

            QTabBar::tab {{
                background: transparent;
                color: {MUTED};
                border: none;
                padding: 10px 15px;
                margin-right: 5px;
                font-size: 11px;
                font-weight: bold;
            }}

            QTabBar::tab:selected {{
                color: {TEXT};
                border-bottom: 2px solid {ACCENT};
            }}

            QTabBar::tab:hover {{
                color: {TEXT};
            }}

            QTabBar::tab:!selected {{
                background: transparent;
            }}

            QTextEdit {{
                background: rgba(255, 255, 255, 5);
                color: {TEXT};
                border: 1px solid {BORDER};
                border-radius: 10px;
                padding: 14px;
                font-size: 13px;
                selection-background-color: {ACCENT};
                selection-color: white;
            }}

            QScrollBar:vertical {{
                background: transparent;
                width: 5px;
                margin: 4px 0;
            }}

            QScrollBar::handle:vertical {{
                background: rgba(255, 255, 255, 65);
                border-radius: 3px;
                min-height: 25px;
            }}

            QScrollBar::add-line:vertical,
            QScrollBar::sub-line:vertical {{
                height: 0px;
            }}
        """)

        self.container_layout.addWidget(self.tabs, 1)

        # Restore saved notes

        for note in self.notes:

            self.add_tab(
                note.get("title", "NOTE"),
                note.get("content", "")
            )

        if self.tabs.count() == 0:
            self.new_note()

    # ------------------------------------------------------
    # FOOTER
    # ------------------------------------------------------

    def build_footer(self):

        footer = QHBoxLayout()

        self.status = QLabel("LOCAL STORAGE  •  AUTO SAVE")

        self.status.setStyleSheet(f"""
            color: {MUTED};
            font-size: 9px;
            letter-spacing: 1px;
            background: transparent;
        """)

        footer.addWidget(self.status)

        footer.addStretch()

        self.counter = QLabel("01")

        self.counter.setStyleSheet(f"""
            color: {ACCENT};
            font-size: 10px;
            font-weight: bold;
            background: transparent;
        """)

        footer.addWidget(self.counter)

        self.container_layout.addLayout(footer)

        self.tabs.currentChanged.connect(
            self.update_counter
        )

    # ------------------------------------------------------
    # TAB MANAGEMENT
    # ------------------------------------------------------

    def add_tab(self, title, content=""):

        editor = QTextEdit()

        editor.setAcceptRichText(False)

        editor.setPlainText(content)

        editor.textChanged.connect(
            self.save_notes
        )

        index = self.tabs.addTab(
            editor,
            title
        )

        self.tabs.setCurrentIndex(index)

        self.update_counter()

        return editor

    def new_note(self):

        number = self.tabs.count() + 1

        title = f"NOTE {number:02d}"

        self.add_tab(title)

        self.save_notes()

    def delete_note(self):

        index = self.tabs.currentIndex()

        if index < 0:
            return

        self.tabs.removeTab(index)

        # Keep at least one empty note available

        if self.tabs.count() == 0:
            self.add_tab("NOTE 01")

        self.save_notes()

        self.update_counter()

    def update_counter(self, *args):

        current = self.tabs.currentIndex() + 1

        total = self.tabs.count()

        self.counter.setText(
            f"{current:02d} / {total:02d}"
        )

    # ------------------------------------------------------
    # STORAGE
    # ------------------------------------------------------

    def load_notes(self):

        DATA_DIR.mkdir(
            parents=True,
            exist_ok=True
        )

        if not DATA_FILE.exists():
            self.notes = [
                {
                    "title": "NOTE 01",
                    "content": ""
                }
            ]
            return

        try:

            with open(
                DATA_FILE,
                "r",
                encoding="utf-8"
            ) as file:

                data = json.load(file)

            if isinstance(data, list):

                self.notes = [
                    note for note in data
                    if isinstance(note, dict)
                ]

            else:

                self.notes = []

        except (json.JSONDecodeError, OSError):

            self.notes = [
                {
                    "title": "NOTE 01",
                    "content": ""
                }
            ]

    def save_notes(self, *args):

        DATA_DIR.mkdir(
            parents=True,
            exist_ok=True
        )

        data = []

        for index in range(self.tabs.count()):

            editor = self.tabs.widget(index)

            data.append({
                "title": self.tabs.tabText(index),
                "content": editor.toPlainText()
            })

        self.notes = data

        temp_file = DATA_FILE.with_suffix(".tmp")

        try:

            with open(
                temp_file,
                "w",
                encoding="utf-8"
            ) as file:

                json.dump(
                    data,
                    file,
                    indent=4,
                    ensure_ascii=False
                )

            temp_file.replace(DATA_FILE)

        except OSError as error:

            self.status.setText(
                f"SAVE ERROR: {error}"
            )

    # ------------------------------------------------------
    # SHORTCUTS
    # ------------------------------------------------------

    def setup_shortcuts(self):

        QShortcut(
            QKeySequence("Ctrl+T"),
            self,
            activated=self.new_note
        )

        QShortcut(
            QKeySequence("Ctrl+W"),
            self,
            activated=self.delete_note
        )

        QShortcut(
            QKeySequence("Escape"),
            self,
            activated=self.close
        )

    # ------------------------------------------------------
    # CLOSE
    # ------------------------------------------------------

    def closeEvent(self, event):

        self.save_notes()

        event.accept()


# ==========================================================
# APPLICATION ENTRY POINT
# ==========================================================

def main():

    app = QApplication(sys.argv)

    app.setApplicationName("Glass Notepad")

    app.setFont(
        QFont("Inter", 10)
    )

    window = GlassNotepad()

    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
