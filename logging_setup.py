from __future__ import annotations

import faulthandler
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from types import TracebackType
from typing import Protocol

from utils import get_datadir


def _log_dir() -> Path:
    return get_datadir() / "logs"


def _configure_handlers(logger: logging.Logger, *, level: int) -> None:
    log_dir = _log_dir()
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "app.log"
    crash_path = log_dir / "crash.log"

    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    rotating = RotatingFileHandler(
        log_path,
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    rotating.setFormatter(formatter)
    rotating.setLevel(level)
    logger.addHandler(rotating)

    stream = logging.StreamHandler()
    stream.setFormatter(formatter)
    stream.setLevel(level)
    logger.addHandler(stream)

    try:
        crash_handle = crash_path.open("a", encoding="utf-8")
        faulthandler.enable(file=crash_handle)
    except OSError:
        pass


def _install_exception_hooks(logger: logging.Logger) -> None:
    def _handle_exception(
        exc_type: type[BaseException],
        exc: BaseException,
        tb: TracebackType | None,
    ) -> None:
        logger.error("Unhandled exception", exc_info=(exc_type, exc, tb))

    class _ThreadHookArgs(Protocol):
        exc_type: type[BaseException]
        exc_value: BaseException
        exc_traceback: TracebackType | None

    def _handle_thread_exception(args: _ThreadHookArgs) -> None:
        logger.error(
            "Unhandled thread exception",
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )

    sys.excepthook = _handle_exception
    if hasattr(sys, "unraisablehook"):

        class _UnraisableHookArgs(Protocol):
            exc_type: type[BaseException]
            exc_value: BaseException
            exc_traceback: TracebackType | None

        def _handle_unraisable(unraisable: _UnraisableHookArgs) -> None:
            logger.error(
                "Unraisable exception",
                exc_info=(unraisable.exc_type, unraisable.exc_value, unraisable.exc_traceback),
            )

        sys.unraisablehook = _handle_unraisable  # type: ignore[assignment]
    try:
        import threading

        threading.excepthook = _handle_thread_exception  # type: ignore[assignment]
    except Exception:
        pass


def _install_qt_handler(logger: logging.Logger) -> None:
    try:
        from PySide6.QtCore import QtMsgType, qInstallMessageHandler
    except Exception:
        return

    def _handler(mode: QtMsgType, context: object, message: str) -> None:
        try:
            category = getattr(context, "category", "") if context else ""
            file_info = getattr(context, "file", "") if context else ""
            line = getattr(context, "line", 0) if context else 0
            prefix = f"{category} {file_info}:{line}".strip()
        except Exception:
            prefix = ""

        text = f"{prefix} {message}".strip()
        if mode == QtMsgType.QtDebugMsg:
            logger.debug("Qt: %s", text)
        elif mode == QtMsgType.QtInfoMsg:
            logger.info("Qt: %s", text)
        elif mode == QtMsgType.QtWarningMsg:
            logger.warning("Qt: %s", text)
        elif mode == QtMsgType.QtCriticalMsg:
            logger.error("Qt: %s", text)
        elif mode == QtMsgType.QtFatalMsg:
            logger.critical("Qt: %s", text)
        else:
            logger.info("Qt: %s", text)

    qInstallMessageHandler(_handler)


def setup_logging(level: int = logging.INFO) -> None:
    logger = logging.getLogger()
    logger.setLevel(level)
    _configure_handlers(logger, level=level)
    _install_exception_hooks(logger)
    _install_qt_handler(logger)
