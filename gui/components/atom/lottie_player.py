import math

import rlottie_python
from PySide6.QtCore import Qt, QTimer, Signal, Slot
from PySide6.QtGui import QPainter, QPaintEvent, QPalette, QPixmap
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget


class LottiePlayer(QLabel):
    frameChanged = Signal(int)

    def __init__(
        self,
        lottie_path: str,
        fps: float | None = None,
        scale: float = 1.0,
        loop: bool = True,
        supersample: float = 2.0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.anim = rlottie_python.LottieAnimation(lottie_path)
        self.comp_w, self.comp_h = self.anim.lottie_animation_get_size()
        self.fr = float(self.anim.lottie_animation_get_framerate())
        self.total_frames = int(self.anim.lottie_animation_get_totalframe())

        self.loop = loop
        self.scale = float(scale)
        self.supersample = float(max(1.0, supersample))
        self.fps = float(fps) if fps else self.fr or 60.0
        self.frame = 0

        self.setScaledContents(False)
        self.setBackgroundRole(QPalette.ColorRole.Base)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

        base_w = int(self.comp_w * self.scale)
        base_h = int(self.comp_h * self.scale)
        self.setFixedSize(base_w, base_h)

        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self.set_fps(self.fps)
        self.play()

    def play(self) -> None:
        if not self._timer.isActive():
            self._timer.start()

    def pause(self) -> None:
        self._timer.stop()

    def stop(self) -> None:
        self._timer.stop()
        self.frame = 0
        self._render(self.frame)

    def set_fps(self, fps: float) -> None:
        self.fps = float(max(1.0, fps))
        self._timer.setInterval(int(1000.0 / self.fps))

    def set_scale(self, scale: float) -> None:
        self.scale = float(max(0.05, scale))
        base_w = int(self.comp_w * self.scale)
        base_h = int(self.comp_h * self.scale)
        self.setFixedSize(base_w, base_h)
        self._render(self.frame)

    def set_supersample(self, factor: float) -> None:
        self.supersample = float(max(1.0, factor))
        self._render(self.frame)

    @Slot()
    def _tick(self) -> None:
        next_frame = self.frame + 1
        if next_frame >= self.total_frames:
            if self.loop:
                next_frame = 0
            else:
                self.pause()
                return
        self.frame = next_frame
        self._render(self.frame)
        self.frameChanged.emit(self.frame)

    def _render(self, frame_idx: int) -> None:
        try:
            dpr = float(self.devicePixelRatioF())
        except AttributeError:
            dpr = 1.0
        if dpr <= 0:
            dpr = 1.0

        target_w = max(1, math.ceil(self.width() * dpr))
        target_h = max(1, math.ceil(self.height() * dpr))

        bleed = 0
        render_w = (target_w + 2 * bleed) * max(1, int(self.supersample))
        render_h = (target_h + 2 * bleed) * max(1, int(self.supersample))

        img = self.anim.render_pillow_frame(
            frame_num=int(frame_idx),
            width=int(render_w),
            height=int(render_h),
        ).convert("RGBA")

        if bleed:
            img = img.crop((bleed, bleed, bleed + target_w, bleed + target_h))

        if (img.width, img.height) != (target_w, target_h):
            from PIL import Image

            img = img.resize((target_w, target_h), Image.Resampling.LANCZOS)

        from PIL.ImageQt import ImageQt

        q_img = ImageQt(img).copy()
        pixmap = QPixmap.fromImage(q_img)
        pixmap.setDevicePixelRatio(dpr)
        self.setPixmap(pixmap)

    def paintEvent(self, event: QPaintEvent) -> None:
        pixmap = self.pixmap()
        if not pixmap or pixmap.isNull():
            return super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawPixmap(self.rect(), pixmap)
        painter.end()
        return None
