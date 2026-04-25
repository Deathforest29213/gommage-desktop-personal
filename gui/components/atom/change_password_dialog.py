from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QObject, QSize, Qt, Signal, Slot
from PySide6.QtGui import QIcon, QMovie
from PySide6.QtWidgets import QGraphicsOpacityEffect, QLabel, QVBoxLayout, QWidget

from gui.components.particle import FloatingLabelLineEdit
from gui.components.particle.button import Button
from gui.utils import resolve_theme_name
from utils import get_loading_gif_path

if TYPE_CHECKING:
    from gui.app import MainWidget


class ChangePasswordDialog(QWidget):
    on_change_password = Signal(str, str)
    _MODAL_WIDTH = 420
    _MODAL_HEIGHT = 376
    _FIELD_WIDTH = 320

    def __init__(self, parent: "MainWidget") -> None:
        super().__init__()
        self._parent = parent
        self._allow_outside_close = False
        self._filter_installed = False
        self._loading_variant: str | None = None
        self.setObjectName("changePasswordDialog")

        self.v_layout = QVBoxLayout()
        self.v_layout.setContentsMargins(0, 0, 0, 0)
        self.v_layout.setSpacing(12)
        self.title_label = QLabel("Cambiar contraseña")
        self.title_label.setObjectName("changePasswordTitle")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.form_container = QWidget(self)
        self.form_container.setObjectName("changePasswordForm")
        self.form_layout = QVBoxLayout(self.form_container)
        self.form_layout.setContentsMargins(0, 0, 0, 0)
        self.form_layout.setSpacing(12)
        self.form_layout.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        self.current_password_line_edit = FloatingLabelLineEdit("Ingrese la contraseña actual")
        self.current_password_line_edit.set_fluid_width(280, self._FIELD_WIDTH)
        self.current_password_line_edit.set_password_mode(True, show_toggle=True)
        self.current_password_label = QLabel()
        self.incorrect_current_password_opacity = QGraphicsOpacityEffect(
            self.current_password_label
        )
        self.incorrect_current_password_opacity.setOpacity(0)
        self.current_password_label.setGraphicsEffect(self.incorrect_current_password_opacity)
        self.current_password_label.setText("* La contraseña actual no es correcta")
        self.current_password_label.setStyleSheet("QLabel {color: red}")
        self.current_password_label.setWordWrap(True)
        self.current_password_label.setFixedWidth(self._FIELD_WIDTH)
        self.current_password_label.setAlignment(Qt.AlignmentFlag.AlignLeft)

        self.new_password_line_edit = FloatingLabelLineEdit("Ingrese la contraseña nueva")
        self.new_password_line_edit.set_fluid_width(280, self._FIELD_WIDTH)
        self.new_password_line_edit.set_password_mode(True, show_toggle=True)
        self.password_confirm_line_edit = FloatingLabelLineEdit("Confirme la contraseña")
        self.password_confirm_line_edit.set_fluid_width(280, self._FIELD_WIDTH)
        self.password_confirm_line_edit.set_password_mode(True, show_toggle=True)
        self.new_password_label = QLabel()
        self.incorrect_new_password_opacity = QGraphicsOpacityEffect(self.new_password_label)
        self.incorrect_new_password_opacity.setOpacity(0)
        self.new_password_label.setGraphicsEffect(self.incorrect_new_password_opacity)
        self.new_password_label.setText("* La nueva contraseña y su confirmación no coinciden")
        self.new_password_label.setStyleSheet("QLabel {color: red}")
        self.new_password_label.setWordWrap(True)
        self.new_password_label.setFixedWidth(self._FIELD_WIDTH)
        self.new_password_label.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self.change_button = Button("Cambiar contraseña", variant="primary")
        self.change_button.setMinimumHeight(38)
        self.change_button.setMinimumWidth(self._FIELD_WIDTH)
        self.change_button.setMaximumWidth(self._FIELD_WIDTH)
        self.change_button.clicked.connect(self.on_button_clicked)

        self.current_password_layout = QVBoxLayout()
        self.current_password_layout.setContentsMargins(0, 0, 0, 0)
        self.current_password_layout.setSpacing(6)
        self.current_password_layout.addWidget(self.current_password_label)
        self.current_password_layout.addWidget(self.current_password_line_edit)

        self.new_password_layout = QVBoxLayout()
        self.new_password_layout.setContentsMargins(0, 0, 0, 0)
        self.new_password_layout.setSpacing(6)
        self.new_password_layout.addWidget(self.new_password_label)
        self.new_password_layout.addWidget(self.new_password_line_edit)
        self.new_password_layout.addWidget(self.password_confirm_line_edit)

        self.form_layout.addLayout(self.current_password_layout)
        self.form_layout.addLayout(self.new_password_layout)

        self.v_layout.addStretch(1)
        self.v_layout.addWidget(self.title_label, 0, Qt.AlignmentFlag.AlignHCenter)
        self.v_layout.addWidget(self.form_container, 0, Qt.AlignmentFlag.AlignHCenter)
        self.v_layout.addStretch(1)
        self.v_layout.addWidget(self.change_button, 0, Qt.AlignmentFlag.AlignHCenter)

        self.gif_movie = QMovie(self)
        self._set_loading_variant(resolve_theme_name(parent))
        self.gif_movie.frameChanged.connect(self.update_button_icon)
        self.gif_movie.start()
        self.change_button.setIconSize(QSize(0, 0))
        self.setLayout(self.v_layout)
        self.hide()
        self._outside_click_filter = _ModalOutsideClickFilter(self)

    def apply_theme(self, palette: dict[str, str]) -> None:
        text_color = palette["text"]
        error_color = palette["error"]
        self.current_password_label.setStyleSheet(f"QLabel {{ color: {error_color}; }}")
        self.new_password_label.setStyleSheet(f"QLabel {{ color: {error_color}; }}")
        self.setStyleSheet(
            f"""
            #changePasswordDialog {{
                background: transparent;
                color: {text_color};
            }}
            #changePasswordTitle {{
                font-size: 18px;
                font-weight: 700;
            }}
            """
        )
        theme_name = palette.get("theme_name", getattr(self._parent, "current_theme", "light"))
        self.set_loading_variant(theme_name)

    @Slot()
    def update_button_icon(self) -> None:
        current_frame = self.gif_movie.currentPixmap()
        self.change_button.setIcon(QIcon(current_frame))

    def close_modal(self) -> None:
        self._allow_outside_close = False
        self._remove_outside_click_filter()
        self._parent.modal.hide_with_fade()
        self._parent.modal.set_hide_on_outside_click(True)
        self._parent.modal.clear_widgets()

    def open_modal(self, allow_outside_close: bool = False) -> None:
        self._parent._sync_modal_theme_before_open(self)
        self._parent.modal.add_widget(self)
        self._parent.modal.panel.setFixedSize(self._MODAL_WIDTH, self._MODAL_HEIGHT)
        self._parent.modal.set_hide_on_outside_click(allow_outside_close)
        self._allow_outside_close = allow_outside_close
        self._reset_form()
        if allow_outside_close:
            self._install_outside_click_filter()
        else:
            self._remove_outside_click_filter()
        self._parent.modal.on_finish.connect(
            self._on_modal_finished, Qt.ConnectionType.UniqueConnection
        )
        self.show()
        self._parent.modal.show_with_fade()

    def on_start_change(self) -> None:
        self.incorrect_current_password_opacity.setOpacity(0)
        self.incorrect_new_password_opacity.setOpacity(0)
        self.change_button.setText("")
        self.change_button.setIconSize(QSize(20, 20))

    def incorrect_current_and_new_password(self) -> None:
        self.incorrect_current_password_opacity.setOpacity(1)
        self.incorrect_new_password_opacity.setOpacity(1)
        self.change_button.setText("Cambiar contraseña")
        self.change_button.setIconSize(QSize(0, 0))

    def incorrect_current_password(self) -> None:
        self.incorrect_current_password_opacity.setOpacity(1)
        self.incorrect_new_password_opacity.setOpacity(0)
        self.change_button.setText("Cambiar contraseña")
        self.change_button.setIconSize(QSize(0, 0))

    def incorrect_new_password(self) -> None:
        self.incorrect_current_password_opacity.setOpacity(0)
        self.incorrect_new_password_opacity.setOpacity(1)
        self.change_button.setText("Cambiar contraseña")
        self.change_button.setIconSize(QSize(0, 0))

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

    @Slot()
    def on_button_clicked(self) -> None:
        if self.new_password_line_edit.value() != self.password_confirm_line_edit.value():
            self.incorrect_new_password()
            return
        self.on_change_password.emit(
            self.current_password_line_edit.value(), self.new_password_line_edit.value()
        )

    @Slot()
    def _on_modal_finished(self) -> None:
        if self._parent.modal.v_layout.indexOf(self) == -1:
            return
        self.hide()
        self._parent.modal.clear_widgets()
        self._parent.modal.set_hide_on_outside_click(True)
        self._allow_outside_close = False
        self._remove_outside_click_filter()

    def _install_outside_click_filter(self) -> None:
        if self._filter_installed:
            return
        self._parent.modal.installEventFilter(self._outside_click_filter)
        self._filter_installed = True

    def _remove_outside_click_filter(self) -> None:
        if not self._filter_installed:
            return
        self._parent.modal.removeEventFilter(self._outside_click_filter)
        self._filter_installed = False

    def _reset_form(self) -> None:
        self.current_password_line_edit.set_value("")
        self.new_password_line_edit.set_value("")
        self.password_confirm_line_edit.set_value("")
        self.incorrect_current_password_opacity.setOpacity(0)
        self.incorrect_new_password_opacity.setOpacity(0)
        self.change_button.setText("Cambiar contraseña")
        self.change_button.setIcon(QIcon())
        self.change_button.setIconSize(QSize(0, 0))
        self.current_password_line_edit.line.setFocus()


class _ModalOutsideClickFilter(QObject):
    def __init__(self, dialog: "ChangePasswordDialog") -> None:
        super().__init__(dialog)
        self._dialog = dialog

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if (
            watched is self._dialog._parent.modal
            and self._dialog._allow_outside_close
            and event.type() == QEvent.Type.MouseButtonPress
        ):
            modal = self._dialog._parent.modal
            click_pos = getattr(event, "position", None)
            if callable(click_pos):
                point = click_pos().toPoint()
            else:
                point = getattr(event, "pos", lambda: None)()

            if point is not None and not modal.panel.geometry().contains(point):
                self._dialog.close_modal()
                return True

        return super().eventFilter(watched, event)
