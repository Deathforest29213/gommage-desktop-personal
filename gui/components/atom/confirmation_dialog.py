from typing import TYPE_CHECKING

from PySide6.QtCore import Slot
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from gui.components.particle.button import Button

if TYPE_CHECKING:
    from gui.app import MainWidget


class ConfirmationDialog(QWidget):
    def __init__(self, parent: "MainWidget") -> None:
        super().__init__()
        self._parent = parent
        self.v_layout = QVBoxLayout()
        self.h_layout = QHBoxLayout()
        self.button_confirm = Button("Confirmar", variant="primary")
        self.button_cancel = Button("Cancelar", variant="secondary")
        self.label = QLabel()
        self.v_layout.addWidget(self.label)
        self.v_layout.addLayout(self.h_layout)
        self.h_layout.addWidget(self.button_cancel)
        self.h_layout.addWidget(self.button_confirm)
        self.setLayout(self.v_layout)
        self.button_cancel.clicked.connect(self.close_modal)

    def set_text(self, text: str) -> None:
        self.label.setText(text)

    @Slot()
    def close_modal(self) -> None:
        self._parent.modal.hide_with_fade()
        self._parent.modal.clear_widgets()

    def open_modal(self) -> None:
        self._parent.modal.add_widget(self)
        self._parent.modal.panel.setFixedSize(282, 282)
        self.show()
        self._parent.modal.show_with_fade()
