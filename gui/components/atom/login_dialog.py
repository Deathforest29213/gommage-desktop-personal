from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QObject, QSize, Qt, Signal, Slot
from PySide6.QtGui import QIcon, QKeyEvent, QMovie
from PySide6.QtWidgets import QGraphicsOpacityEffect, QLabel, QLineEdit, QVBoxLayout, QWidget

from gui.components.particle import FloatingLabelLineEdit
from gui.components.particle.button import Button
from gui.utils import format_rut, resolve_theme_name
from utils import get_loading_gif_path, handle_enter_escape

if TYPE_CHECKING:
    from gui.app import MainWidget


class LoginDialog(QWidget):
    on_login = Signal(str, str)

    def __init__(self, parent: "MainWidget") -> None:
        super().__init__()
        self._parent = parent
        self._loading_variant: str | None = None
        self.v_layout = QVBoxLayout()
        self.v_layout.setContentsMargins(0, 0, 0, 0)
        self.v_layout.setSpacing(2)
        self.username_line_edit = FloatingLabelLineEdit("RUT...")
        self.invalid_rut_label = QLabel()
        self.invalid_rut_opacity = QGraphicsOpacityEffect(self.invalid_rut_label)
        self.invalid_rut_opacity.setOpacity(0)
        self.invalid_rut_label.setGraphicsEffect(self.invalid_rut_opacity)
        self.invalid_rut_label.setText("* Rut inválidos...")
        self.invalid_rut_label.setStyleSheet("QLabel {color: red}")
        self.incorrect_login = QLabel()
        self.incorrect_login_opacity = QGraphicsOpacityEffect(self.incorrect_login)
        self.incorrect_login_opacity.setOpacity(0)
        self.incorrect_login.setGraphicsEffect(self.incorrect_login_opacity)
        self.incorrect_login.setText("* Rut o contraseña incorrecta")
        self.incorrect_login.setStyleSheet("QLabel {color: red}")
        self.rut_layout = QVBoxLayout()
        self.rut_layout.setContentsMargins(1, 1, 1, 1)
        self.rut_layout.setSpacing(1)
        self.rut_layout.addWidget(self.invalid_rut_label)
        self.rut_layout.addWidget(self.username_line_edit)
        self.username_line_edit.on_text_changed(format_rut)
        self.password_line_edit = FloatingLabelLineEdit("Contraseña...")
        self.password_line_edit.line.setEchoMode(QLineEdit.EchoMode.Password)
        self.login_button = Button("Ingresar", variant="primary")
        self.login_button.clicked.connect(self.on_login_clicked)
        self._enter_filter = _LoginEnterKeyFilter(self)
        self.username_line_edit.line.installEventFilter(self._enter_filter)
        self.password_line_edit.line.installEventFilter(self._enter_filter)
        self.gif_movie = QMovie(self)
        self._set_loading_variant(resolve_theme_name(parent))
        self.gif_movie.frameChanged.connect(self.update_button_icon)
        self.login_button.setIconSize(QSize(0, 0))
        self.gif_movie.start()
        self.v_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.v_layout.addStretch(1)
        self.v_layout.addLayout(self.rut_layout)
        self.v_layout.addStretch(1)
        self.v_layout.addWidget(self.password_line_edit)
        self.v_layout.addWidget(self.incorrect_login)
        self.v_layout.addStretch(1)
        self.v_layout.addWidget(self.login_button)
        self.setLayout(self.v_layout)

    def apply_theme(self, palette: dict[str, str]) -> None:
        text_color = palette["text"]
        error_color = palette["error"]
        self.invalid_rut_label.setStyleSheet(f"QLabel {{ color: {error_color}; }}")
        self.incorrect_login.setStyleSheet(f"QLabel {{ color: {error_color}; }}")
        self.setStyleSheet(
            f"""
            QWidget {{
                background: transparent;
                color: {text_color};
            }}
            """
        )
        theme = getattr(self._parent, "current_theme", "light")
        from gui.style.theme import THEMES, ThemeName

        theme_name: ThemeName = "light"
        if isinstance(theme, str) and theme in THEMES:
            theme_name = theme  # type: ignore[assignment]
        self.set_loading_variant(theme_name)

    @Slot()
    def update_button_icon(self) -> None:
        current_frame = self.gif_movie.currentPixmap()
        self.login_button.setIcon(QIcon(current_frame))

    def close_modal(self) -> None:
        self.hide()
        self._parent.modal.hide_with_fade()
        self._parent.modal.clear_widgets()
        self._parent.modal.set_hide_on_outside_click(True)

    def open_modal(self) -> None:
        self._parent._sync_modal_theme_before_open(self)
        self._parent.modal.clear_widgets()
        self._parent.modal.add_widget(self)
        self._parent.modal.panel.setFixedSize(282, 282)
        self._parent.modal.set_hide_on_outside_click(False)
        self.username_line_edit.set_value("")
        self.password_line_edit.set_value("")
        self.show()
        self._parent.modal.show_with_fade()

    @Slot()
    def on_login_clicked(self) -> None:
        self.on_login.emit(self.username_line_edit.value(), self.password_line_edit.value())

    def on_start_login(self) -> None:
        self.incorrect_login_opacity.setOpacity(0)
        self.login_button.setText("")
        self.login_button.setIconSize(QSize(20, 20))

    def on_end_login(self) -> None:
        self.login_button.setText("Ingresar")
        self.login_button.setIconSize(QSize(0, 0))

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
        self.update_button_icon()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if handle_enter_escape(event, self.login_button.click):
            return
        super().keyPressEvent(event)


class _LoginEnterKeyFilter(QObject):
    def __init__(self, dialog: "LoginDialog") -> None:
        super().__init__(dialog)
        self._dialog = dialog

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            if handle_enter_escape(event, self._dialog.login_button.click):
                return True
        return super().eventFilter(watched, event)
