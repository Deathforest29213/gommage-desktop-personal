import base64
import time
from collections.abc import Callable
from threading import Event

import cv2
from pyzbar.pyzbar import ZBarSymbol, decode

from utils import QtSignal

PREFS = [cv2.CAP_MSMF, cv2.CAP_ANY, cv2.CAP_DSHOW, cv2.CAP_VFW]


def scan_barcode_once(
    callback: Callable[[str], None],
    stop_event: Event,
    result_signal: QtSignal,
    camera_index: int = 0,
    symbols: ZBarSymbol = None,
    fps_limit: int = 12,
    timeout_sec: float | None = None,
) -> str | None:
    """
    Escanea un código de barras/QR una sola vez, mostrando previsualización en `img`.
    - Pensado para llamarse desde `page.run_thread(...)`.
    - Cualquier actualización de UI se agenda con `page.run_task(...)`.
    - Respeta `stop_flag` y libera la cámara en `finally`.
    - Devuelve el string del código o None si no hubo lectura.
    """

    if symbols is None:
        symbols = [
            ZBarSymbol.EAN13,
            ZBarSymbol.UPCA,
            ZBarSymbol.UPCE,
            ZBarSymbol.EAN8,
            ZBarSymbol.CODE128,
            ZBarSymbol.CODE39,
            ZBarSymbol.I25,  # Interleaved 2 of 5
            ZBarSymbol.DATABAR,
            ZBarSymbol.DATABAR_EXP,
            ZBarSymbol.CODABAR,
            ZBarSymbol.QRCODE,
        ]

    for pref in PREFS:
        cap = cv2.VideoCapture(camera_index, pref)
        if cap.isOpened():
            break
        else:
            cap.release()

    barcode_value = None
    last_push = 0.0
    interval = (1.0 / fps_limit) if fps_limit and fps_limit > 0 else 0.0
    t0 = time.perf_counter()
    found = False

    try:
        while not stop_event.is_set():
            if timeout_sec and (time.perf_counter() - t0) > timeout_sec:
                break

            ok, frame = cap.read()
            if not ok:
                break

            barcodes = decode(frame, symbols=symbols)

            if barcodes:
                b = barcodes[0]
                barcode_value = b.data.decode("utf-8")

                # Dibuja un rectángulo y texto para feedback del usuario
                x, y, w, h = b.rect
                cv2.rectangle(frame, (x, y), (x + w, y + h), (0, 255, 0), 3)
                cv2.putText(
                    frame,
                    barcode_value,
                    (x, max(0, y - 10)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.9,
                    (0, 255, 0),
                    2,
                )

                # Empuja una última vista a la UI con el rectángulo verde
                _, jpeg = cv2.imencode(".jpg", frame)
                b64 = base64.b64encode(jpeg.tobytes()).decode("utf-8")
                callback(b64)

                # Pequeña pausa visual opcional (no UI-blocking)
                time.sleep(0.15)
                found = True
                break

            # Throttling de previsualización para no inundar la UI
            now = time.perf_counter()
            if interval == 0.0 or (now - last_push) >= interval:
                last_push = now
                _, jpeg = cv2.imencode(".jpg", frame)
                b64 = base64.b64encode(jpeg.tobytes()).decode("utf-8")
                callback(b64)

            # Pequeño respiro para el hilo de captura
            time.sleep(0.005)

    finally:
        cap.release()

    if found:
        result_signal.emit(barcode_value)
    return barcode_value
