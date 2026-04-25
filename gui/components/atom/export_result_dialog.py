import os
from typing import TYPE_CHECKING, Optional

from PySide6.QtCore import Qt, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from gui.components.particle.button import Button

if TYPE_CHECKING:
    from gui.app import MainWidget


class ExportResultDialog(QWidget):
    def __init__(self, parent: "MainWidget") -> None:
        super().__init__()
        self._parent = parent
        self.v_layout = QVBoxLayout()
        self.v_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.title_label = QLabel()
        self.title_label.setObjectName("dialogTitle")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_label.setStyleSheet("font-size: 16px; font-weight: bold; margin-bottom: 10px;")

        self.message_label = QLabel()
        self.message_label.setObjectName("dialogMessage")
        self.message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message_label.setWordWrap(True)
        self.message_label.setStyleSheet("font-size: 14px; margin-bottom: 20px;")

        self.h_layout = QHBoxLayout()
        self.h_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.button_ok = Button("OK", variant="primary")
        self.button_ok.clicked.connect(self.close_modal)

        self.button_copy = Button("Copiar Ruta", variant="secondary")
        self.button_copy.hide()

        self.v_layout.addWidget(self.title_label)
        self.v_layout.addWidget(self.message_label)
        self.v_layout.addLayout(self.h_layout)

        self.h_layout.addWidget(self.button_copy)
        self.h_layout.addWidget(self.button_ok)

        self.setLayout(self.v_layout)
        self._current_path: Optional[str] = None

        self.button_copy.clicked.connect(self._copy_path)

    def show_success(self, path: str) -> None:
        self.title_label.setText("Exportación Exitosa")
        self.message_label.setText(f"Datos exportados correctamente a:\n{path}")
        self._current_path = path
        self.button_copy.show()
        self._open()

    def show_error(self, error_msg: str) -> None:
        self.title_label.setText("Error en la Exportación")
        self.message_label.setText(f"Ocurrió un error técnico al exportar:\n\n{error_msg}")
        self._current_path = None
        self.button_copy.hide()
        self._open()

    @Slot()
    def _copy_path(self) -> None:
        if self._current_path:
            dir_path = os.path.dirname(self._current_path)
            QGuiApplication.clipboard().setText(dir_path)

    @Slot()
    def close_modal(self) -> None:
        self._parent.modal.hide_with_fade()
        self._parent.modal.clear_widgets()

    def _open(self) -> None:
        self._parent.modal.add_widget(self)
        self._parent.modal.panel.setFixedSize(400, 250)
        self.show()
        self._parent.modal.show_with_fade()
