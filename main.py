import asyncio
import functools
import logging
import sys

import qasync
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from gui.app import MainWidget
from logging_setup import setup_logging
from pyside_query.query_client import QueryClient
from pyside_query.query_client.refetch_policy import RefetchPolicy
from realtime import WsHubRealtimeClient
from updates import UpdateStatus, check_for_updates
from utils import init_files

UPDATE_CHECK_DELAY_SECONDS = 12.0


async def async_main(app: QApplication) -> None:
    init_files()

    query_client = QueryClient[object]()
    RefetchPolicy.init(query_client, parent=app)

    widget = MainWidget()
    realtime_client = WsHubRealtimeClient(on_event=widget.handle_realtime_notification)
    realtime_client.start()
    widget.show()

    async def _run_update_check() -> None:
        await asyncio.sleep(UPDATE_CHECK_DELAY_SECONDS)
        try:
            update_result = await asyncio.to_thread(check_for_updates)
        except Exception as exc:  # pragma: no cover - defensive
            logging.exception("Unhandled error during auto-update check")
            error_message = str(exc)
            QTimer.singleShot(0, lambda: widget.show_update_error(error_message))
            return
        if update_result.status == UpdateStatus.ERROR and update_result.error:
            logging.warning("Auto-update check failed: %s", update_result.error)

        def _dispatch_result() -> None:
            if update_result.status == UpdateStatus.UPDATE_AVAILABLE and update_result.manifest:
                widget.queue_update_prompt(update_result.manifest)
            elif update_result.status == UpdateStatus.ERROR and update_result.error:
                widget.show_update_error(update_result.error)

        QTimer.singleShot(0, _dispatch_result)

    asyncio.create_task(_run_update_check())
    loop = asyncio.get_running_loop()
    quit_fut: asyncio.Future[None] = loop.create_future()

    def _mark_quit() -> None:
        if not quit_fut.done():
            quit_fut.set_result(None)

    app.aboutToQuit.connect(_mark_quit)
    app.lastWindowClosed.connect(_mark_quit)
    widget.destroyed.connect(_mark_quit)
    try:
        await quit_fut
    finally:
        await realtime_client.stop()
        RefetchPolicy.shutdown_instance()


if __name__ == "__main__":
    setup_logging(logging.INFO)
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(True)
    try:
        asyncio.run(
            async_main(app),
            loop_factory=functools.partial(qasync.QEventLoop, app),
        )
    except RuntimeError as exc:
        if "Event loop stopped before Future completed." not in str(exc):
            raise
