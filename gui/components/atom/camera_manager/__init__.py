from collections.abc import Callable
from threading import Event, Thread
from typing import TYPE_CHECKING, cast

from PySide6.QtCore import QByteArray, QObject, QTimer, Signal, Slot
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QLabel

from gui.components.atom.camera_manager.scanner_barcode_live import scan_barcode_once
from gui.components.particle import Modal
from utils import QtSignal, SingletonMeta

if TYPE_CHECKING:
    from gui.app import MainWidget

STOP_EVENT = Event()


class CameraManager(metaclass=SingletonMeta):
    def __init__(self, parent: "MainWidget") -> None:
        super().__init__()
        self.is_open = False
        self.parent = parent
        self.control_center: ControlCenter | None = None
        self.parent.modal.on_finish.connect(self.on_finish)
        self.callback: Callable[[str, "MainWidget"], None] | None = None

    def set_callback(self, callback: Callable[[str, "MainWidget"], None]) -> None:
        self.callback = callback

    @Slot()
    def on_finish(self) -> None:
        STOP_EVENT.set()
        self.is_open = False

    def start_thread(self) -> None:
        if not self.control_center:
            return
        thread = Thread(
            daemon=True,
            target=scan_barcode_once,
            args=(
                self.control_center.up_camera_callback,
                STOP_EVENT,
                self.control_center.result_signal,
            ),
        )
        thread.start()

    def close_modal(self) -> None:
        self.parent.modal.hide_with_fade()
        self.parent.modal.clear_widgets()

    def open_modal(self) -> None:
        self.control_center = ControlCenter(self.parent.modal)
        if not self.is_open:
            STOP_EVENT.clear()
            self.start_thread()
        self.parent.modal.show_with_fade()

        def _handle_result(barcode: str) -> None:
            if self.callback:
                self.callback(barcode, self.parent)
            self.close_modal()

        self.control_center.result_signal.connect(
            lambda barcode: QTimer.singleShot(1000, lambda: _handle_result(barcode))
        )


class CameraDisplay(QLabel):
    def __init__(self) -> None:
        super().__init__()

    def update_frame(self, image: QImage) -> None:
        self.setScaledContents(True)
        self.setPixmap(QPixmap.fromImage(image))


class ControlCenter(QObject):
    up_camera_signal = cast(QtSignal, Signal(QImage))
    result_signal = cast(QtSignal, Signal(str))
    up_camera = None

    def __init__(self, parent: Modal) -> None:
        super().__init__()
        self.up_camera = CameraDisplay()
        parent.add_widget(self.up_camera)
        parent.panel.setFixedSize(500, 400)
        self.up_camera_signal.connect(self.up_camera.update_frame)
        self.up_camera.show()

    def up_camera_callback(self, b64: str) -> None:
        try:
            byte_array = QByteArray.fromBase64(b64.encode("utf-8"))
            image = QImage()
            image.loadFromData(byte_array)
            self.up_camera_signal.emit(image)

        except Exception as e:
            print(e)
