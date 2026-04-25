from typing import TYPE_CHECKING

from PySide6.QtCore import QSize, Qt, Signal, Slot
from PySide6.QtGui import QIcon, QKeyEvent, QMovie
from PySide6.QtWidgets import QGraphicsOpacityEffect, QLabel, QVBoxLayout, QWidget

from gui.components.particle import FloatingLabelLineEdit
from gui.components.particle.button import Button
from gui.utils import format_license_key, resolve_theme_name
from utils import get_loading_gif_path, handle_enter_escape

if TYPE_CHECKING:
    from gui.app import MainWidget


class LicenseDialog(QWidget):
    submitted = Signal(str)

    def __init__(self, parent: "MainWidget") -> None:
        super().__init__()
        self._parent = parent
        self._loading_variant: str | None = None

        self._layout = QVBoxLayout()
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(12)
        self.setLayout(self._layout)

        self.title_label = QLabel("Activar licencia", self)
        self.title_label.setObjectName("licenseDialogTitle")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.description_label = QLabel(
            "Ingresa la clave de licencia entregada por soporte. "
            "\nLa clave tiene el formato XXXXX-XXXXX-XXXXX-XXXXX-XXXXX.",
        )
        self.description_label.setWordWrap(True)
        self.description_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.input_field = FloatingLabelLineEdit("Clave de licencia")
        self.input_field.line.setMaxLength(29)
        self.input_field.setMaximumWidth(400)
        self.input_field.on_text_changed(format_license_key)

        self.error_label = QLabel("", self)
        self.error_label_opacity = QGraphicsOpacityEffect(self.error_label)
        self.error_label_opacity.setOpacity(0)
        self.error_label.setGraphicsEffect(self.error_label_opacity)

        self.submit_button = Button("Activar", variant="primary")
        self.submit_button.setIcon(QIcon())
        self.submit_button.setIconSize(QSize(0, 0))
        self.submit_button.setAutoDefault(True)

        self.button_row = QWidget(self)
        self.button_layout = QVBoxLayout(self.button_row)
        self.button_layout.setContentsMargins(0, 0, 0, 0)
        self.button_layout.setSpacing(8)
        self.button_layout.addWidget(self.submit_button)

        self._layout.addWidget(self.title_label)
        self._layout.addWidget(self.description_label)
        self._layout.addWidget(self.input_field)
        self._layout.addWidget(self.error_label)
        self._layout.addWidget(self.button_row)

        self.submit_button.clicked.connect(self._on_submit_clicked)

        self.gif_movie = QMovie(self)
        self._set_loading_variant(resolve_theme_name(parent))
        self.gif_movie.frameChanged.connect(self._update_button_icon)
        self.gif_movie.stop()

    def apply_theme(self, palette: dict[str, str]) -> None:
        text = palette["text"]
        error = palette["error"]

        self.setStyleSheet(
            f"""
            QWidget {{
                background: transparent;
                color: {text};
            }}
            #licenseDialogTitle {{
                font-size: 16px;
                font-weight: 600;
            }}
            """
        )
        self.error_label.setStyleSheet(f"QLabel {{ color: {error}; }}")

        theme_name = resolve_theme_name(self._parent)
        self.set_loading_variant(theme_name)

    def open_modal(self) -> None:
        self._parent._sync_modal_theme_before_open(self)
        self._parent.modal.add_widget(self)
        self._parent.modal.panel.setFixedSize(360, 320)
        self._parent.modal.set_hide_on_outside_click(False)
        self._set_error("")
        self.submit_button.setEnabled(True)
        self.submit_button.setText("Activar")
        self.submit_button.setIcon(QIcon())
        self.submit_button.setIconSize(QSize(0, 0))
        self.show()
        self._parent.modal.show_with_fade()

    def close_modal(self) -> None:
        self.hide()
        self._parent.modal.hide_with_fade()
        self._parent.modal.clear_widgets()
        self._parent.modal.set_hide_on_outside_click(True)

    def start_loading(self) -> None:
        self.submit_button.setEnabled(False)
        self.submit_button.setText("")
        self.submit_button.setIconSize(QSize(20, 20))
        self.gif_movie.start()
        self._update_button_icon()

    def stop_loading(self) -> None:
        self.gif_movie.stop()
        self.submit_button.setEnabled(True)
        self.submit_button.setText("Activar")
        self.submit_button.setIcon(QIcon())
        self.submit_button.setIconSize(QSize(0, 0))

    def show_error(self, message: str) -> None:
        self._set_error(message)

    def _set_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label_opacity.setOpacity(1 if message else 0)

    @Slot()
    def _on_submit_clicked(self) -> None:
        value = self.input_field.value().replace("_", "").strip()
        self.submitted.emit(value)

    def set_loading_variant(self, theme: str) -> None:
        self._set_loading_variant(theme)

    def _set_loading_variant(self, theme: str) -> None:
        variant = "dark" if theme == "dark" else "light"
        if variant == self._loading_variant:
            return
        path = get_loading_gif_path(variant)
        running = self.gif_movie.state() == QMovie.MovieState.Running
        self.gif_movie.stop()
        self.gif_movie.setFileName(path)
        self.gif_movie.jumpToFrame(0)
        self._loading_variant = variant
        self.gif_movie.start()
        if not running:
            self.gif_movie.stop()
        self._update_button_icon()

    @Slot()
    def _update_button_icon(self) -> None:
        current_frame = self.gif_movie.currentPixmap()
        self.submit_button.setIcon(QIcon(current_frame))

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if handle_enter_escape(event, self.submit_button.click):
            return
        super().keyPressEvent(event)
