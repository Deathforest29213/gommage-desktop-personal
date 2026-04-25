from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QProgressBar, QVBoxLayout, QWidget

from gui.components.atom.lottie_player import LottiePlayer
from gui.utils import get_resource

if TYPE_CHECKING:
    from gui.app import MainWidget


class LoadingDialog(QWidget):
    def __init__(self, parent: "MainWidget"):
        super().__init__()
        self._parent = parent
        self.setObjectName("loading")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedSize(250, 250)
        self.player = LottiePlayer(get_resource("assets/lottie/loading.json"), 60, 0.5)
        self.player.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message_label = QLabel("", self)
        self.message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message_label.setWordWrap(True)
        self.message_label.setStyleSheet("color:#0f172a; font-size:14px; margin-top:8px;")
        self.loading_bar = QProgressBar()
        self.loading_bar.setStyleSheet("""
QProgressBar {
    background-color: #1D242B;
    border: 1px solid 415159;
    border-radius: 6px;
    text-align: center;
    color: #EDEDED;
    padding: 2px;
}

QProgressBar::chunk {
    background-color: #48cae4;
    border-radius: 6px;
}

QProgressBar[minimum="0"][maximum="0"]::chunk {
    background-color: #48cae4;
}
""")
        self.loading_bar.setSizePolicy(
            self.loading_bar.sizePolicy().horizontalPolicy().Expanding,
            self.loading_bar.sizePolicy().verticalPolicy().Fixed,
        )
        self.loading_bar.hide()
        self.v_layout = QVBoxLayout()
        self.v_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.v_layout.setContentsMargins(16, 16, 16, 16)
        self.v_layout.addWidget(self.player, alignment=Qt.AlignmentFlag.AlignCenter)
        self.v_layout.addWidget(self.message_label, alignment=Qt.AlignmentFlag.AlignCenter)

        # Add loading bar, properly stretched
        self.loading_bar.setSizePolicy(
            self.loading_bar.sizePolicy().horizontalPolicy().Expanding,
            self.loading_bar.sizePolicy().verticalPolicy().Fixed,
        )
        self.v_layout.addWidget(self.loading_bar, alignment=Qt.AlignmentFlag.AlignCenter)

        self.setLayout(self.v_layout)
        self.setStyleSheet("""
            #loading {
                background-color: #E8DDB5;
                border-radius: 125px;
            }
        """)

    def close_modal(self) -> None:
        parent = self._parent
        parent.modal.hide_with_fade()
        parent.modal.clear_widgets()
        parent.modal.set_hide_on_outside_click(True)
        apply_theme = getattr(parent, "_apply_theme_to_modals", None)
        if callable(apply_theme):
            apply_theme()

    def open_modal(self) -> None:
        self._parent.modal.clear_widgets()  # Assure modal is clean

        # Center the loading dialog strictly inside the modal's layout
        self._parent.modal.add_widget(self)

        self._parent.modal.set_hide_on_outside_click(False)
        self._parent.modal.panel.setFixedSize(282, 282)
        self._parent.modal.panel.setStyleSheet("""
            #panel {
                background-color: transparent;
                border: none;
            }
        """)
        self.show()
        self._parent.modal.show_with_fade()

    def set_loading(self, is_loading: bool, show_progress: bool = False) -> None:
        if is_loading:
            if show_progress:
                self.loading_bar.show()
                self.loading_bar.setValue(0)
            self.open_modal()
        else:
            self.close_modal()
            self.loading_bar.hide()
            self.message_label.setText("")

    def set_loading_bar_value(self, value: int) -> None:
        self.loading_bar.setValue(value)

    def config_loading_bar(self, min_v: int, max_v: int) -> None:
        self.loading_bar.setMinimum(min_v)
        self.loading_bar.setMaximum(max_v)

    def set_loading_text(self, text: str | None) -> None:
        self.message_label.setText(text or "")
