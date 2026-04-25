from __future__ import annotations

from typing import cast

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QClipboard, QContextMenuEvent
from PySide6.QtWidgets import (
    QApplication,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QTableView,
    QTextEdit,
    QWidget,
)

TextWidget = QLineEdit | QTextEdit | QPlainTextEdit
ContextWidget = TextWidget | QTableView


class AppTextContextMenuFilter(QObject):
    """App-wide basic context menu for text inputs."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() != QEvent.Type.ContextMenu:
            return False
        widget = self._as_context_widget(watched)
        if widget is None or not widget.isEnabled():
            return False
        context_event = cast(QContextMenuEvent, event)
        self._show_menu(widget, watched, context_event)
        return True

    def _as_context_widget(self, watched: QObject) -> ContextWidget | None:
        if isinstance(watched, QLineEdit | QTextEdit | QPlainTextEdit):
            return watched
        if isinstance(watched, QTableView):
            return watched
        if isinstance(watched, QWidget):
            parent = watched.parentWidget()
            if isinstance(parent, QTableView):
                return parent
        return None

    def _show_menu(self, widget: ContextWidget, watched: QObject, event: QContextMenuEvent) -> None:
        if isinstance(widget, QTableView):
            self._show_table_menu(widget, watched, event)
            return
        self._show_text_menu(widget, event)

    def _show_text_menu(self, widget: TextWidget, event: QContextMenuEvent) -> None:
        menu = QMenu(widget)

        cut_action = menu.addAction("Cortar")
        copy_action = menu.addAction("Copiar")
        paste_action = menu.addAction("Pegar")
        menu.addSeparator()
        select_all_action = menu.addAction("Seleccionar todo")

        can_cut, can_copy, can_paste, can_select_all = self._action_state(widget)
        cut_action.setEnabled(can_cut)
        copy_action.setEnabled(can_copy)
        paste_action.setEnabled(can_paste)
        select_all_action.setEnabled(can_select_all)

        if can_cut:
            cut_action.triggered.connect(widget.cut)
        if can_copy:
            copy_action.triggered.connect(widget.copy)
        if can_paste:
            paste_action.triggered.connect(widget.paste)
        if can_select_all:
            select_all_action.triggered.connect(widget.selectAll)

        menu.exec(event.globalPos())

    def _show_table_menu(
        self, table: QTableView, watched: QObject, event: QContextMenuEvent
    ) -> None:
        menu = QMenu(table)

        cut_action = menu.addAction("Cortar")
        copy_action = menu.addAction("Copiar")
        paste_action = menu.addAction("Pegar")
        menu.addSeparator()
        select_all_action = menu.addAction("Seleccionar todo")

        copy_text = self._table_copy_text(table, watched, event)
        cut_action.setEnabled(False)
        copy_action.setEnabled(bool(copy_text))
        paste_action.setEnabled(False)
        select_all_action.setEnabled(False)

        if copy_text:
            copy_action.triggered.connect(lambda: QApplication.clipboard().setText(copy_text))

        menu.exec(event.globalPos())

    def _table_copy_text(
        self, table: QTableView, watched: QObject, event: QContextMenuEvent
    ) -> str:
        index = None
        if isinstance(watched, QWidget):
            index = table.indexAt(watched.mapTo(table.viewport(), event.pos()))
        if index is None or not index.isValid():
            current = table.currentIndex()
            index = current if current.isValid() else None
        if index is None or not index.isValid():
            return ""
        value = index.data()
        return "" if value is None else str(value)

    def _action_state(self, widget: TextWidget) -> tuple[bool, bool, bool, bool]:
        clipboard = QApplication.clipboard()
        has_clipboard_text = self._clipboard_has_text(clipboard)

        if isinstance(widget, QLineEdit):
            has_selection = widget.hasSelectedText()
            is_password = widget.echoMode() != QLineEdit.EchoMode.Normal
            can_copy = has_selection and not is_password
            can_cut = can_copy and not widget.isReadOnly()
            can_paste = has_clipboard_text and not widget.isReadOnly()
            can_select_all = bool(widget.text())
            return can_cut, can_copy, can_paste, can_select_all

        cursor = widget.textCursor()
        has_selection = cursor.hasSelection()
        can_copy = has_selection
        can_cut = has_selection and not widget.isReadOnly()
        can_paste = has_clipboard_text and not widget.isReadOnly()
        can_select_all = bool(widget.toPlainText())
        return can_cut, can_copy, can_paste, can_select_all

    def _clipboard_has_text(self, clipboard: QClipboard | None) -> bool:
        if clipboard is None:
            return False
        text = clipboard.text()
        return bool(text)
