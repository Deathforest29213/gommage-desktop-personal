from __future__ import annotations

import argparse
import io
import pathlib
import re
import statistics
import sys
from collections import defaultdict
from dataclasses import dataclass
from typing import TextIO

APP_LINE_PATTERN = re.compile(r"\[perf\]\s+(.+)$")
THEME_LINE_PATTERN = re.compile(r"\[theme-perf\]\s+(.+)$")
TOKEN_PATTERN = re.compile(r"(\w+)=([^\s]+)")


@dataclass(frozen=True)
class PerfEntry:
    source: str
    label: str
    ms: float
    fields: dict[str, str]


def _default_log_path() -> pathlib.Path:
    home = pathlib.Path.home()
    if sys.platform == "linux":
        return home / ".local" / "share" / "gommage-desktop" / "logs" / "app.log"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "gommage-desktop" / "logs" / "app.log"
    return home / "AppData" / "Local" / "Xiramed Desktop" / "logs" / "app.log"


def _percentile(sorted_values: list[float], p: float) -> float:
    if not sorted_values:
        return 0.0
    idx = (len(sorted_values) - 1) * p
    lo = int(idx)
    hi = min(lo + 1, len(sorted_values) - 1)
    frac = idx - lo
    return sorted_values[lo] * (1.0 - frac) + sorted_values[hi] * frac


def _parse_entries(text: str) -> list[PerfEntry]:
    entries: list[PerfEntry] = []
    for line in text.splitlines():
        match = APP_LINE_PATTERN.search(line)
        source = "app"
        if match is None:
            match = THEME_LINE_PATTERN.search(line)
            source = "theme"
        if match is None:
            continue
        tokens = dict(TOKEN_PATTERN.findall(match.group(1)))
        label = tokens.get("label")
        raw_ms = tokens.get("ms")
        if not label or raw_ms is None:
            continue
        try:
            ms = float(raw_ms)
        except ValueError:
            continue
        entries.append(PerfEntry(source=source, label=label, ms=ms, fields=tokens))
    return entries


def _stats_rows(entries: list[PerfEntry]) -> list[tuple[str, int, float, float, float, float]]:
    grouped: dict[str, list[float]] = defaultdict(list)
    for entry in entries:
        grouped[entry.label].append(entry.ms)

    rows: list[tuple[str, int, float, float, float, float]] = []
    for label, values in grouped.items():
        sorted_values = sorted(values)
        rows.append(
            (
                label,
                len(values),
                statistics.fmean(values),
                _percentile(sorted_values, 0.50),
                _percentile(sorted_values, 0.95),
                sorted_values[-1],
            )
        )
    rows.sort(key=lambda row: (row[4], row[5], row[2]), reverse=True)
    return rows


def _theme_app_entries(entries: list[PerfEntry]) -> list[PerfEntry]:
    return [
        entry
        for entry in entries
        if entry.source == "app" and entry.label.startswith("desktop.theme.")
    ]


def _theme_perf_entries(entries: list[PerfEntry]) -> list[PerfEntry]:
    return [entry for entry in entries if entry.source == "theme"]


def _theme_request_ids(entries: list[PerfEntry]) -> set[str]:
    request_ids: set[str] = set()
    for entry in entries:
        request_id = entry.fields.get("client_request_id")
        if request_id and request_id.startswith("theme-"):
            request_ids.add(request_id)
        request_id = entry.fields.get("request_id")
        if request_id and request_id.startswith("theme-"):
            request_ids.add(request_id)
    return request_ids


def _related_io_entries(entries: list[PerfEntry], request_ids: set[str]) -> list[PerfEntry]:
    related: list[PerfEntry] = []
    if not request_ids:
        return related
    for entry in entries:
        request_id = entry.fields.get("client_request_id") or entry.fields.get("request_id")
        if request_id in request_ids and (
            entry.label.startswith("desktop.http.")
            or entry.label.startswith("desktop.query.")
            or entry.label.startswith("desktop.residues.")
        ):
            related.append(entry)
    return related


def _format_rows(rows: list[tuple[str, int, float, float, float, float]], *, top: int) -> list[str]:
    rendered: list[str] = []
    for label, count, mean, p50, p95, vmax in rows[:top]:
        rendered.append(
            f"- {label}: n={count} mean={mean:.2f}ms p50={p50:.2f}ms "
            f"p95={p95:.2f}ms max={vmax:.2f}ms"
        )
    return rendered


def _broadcast_group_rows(entries: list[PerfEntry]) -> list[tuple[str, int, float, float, float]]:
    grouped: dict[str, list[float]] = defaultdict(list)
    for entry in entries:
        if entry.label != "desktop.theme.manager.broadcast.group":
            continue
        root_type = entry.fields.get("root_type", "unknown")
        grouped[root_type].append(entry.ms)

    rows: list[tuple[str, int, float, float, float]] = []
    for root_type, values in grouped.items():
        rows.append(
            (
                root_type,
                len(values),
                statistics.fmean(values),
                _percentile(sorted(values), 0.95),
                max(values),
            )
        )
    rows.sort(key=lambda row: (row[3], row[4], row[2]), reverse=True)
    return rows


def _category_breakdown(
    theme_app_entries: list[PerfEntry],
    related_io_entries: list[PerfEntry],
) -> dict[str, float]:
    totals = {"styles": 0.0, "render": 0.0, "animation": 0.0, "red": 0.0}

    related_io_keys = {id(entry) for entry in related_io_entries}
    for entry in theme_app_entries:
        label = entry.label
        if id(entry) in related_io_keys:
            totals["red"] += entry.ms
            continue
        if any(token in label for token in ("animation", "fps", "frame", "drawer")):
            totals["animation"] += entry.ms
            continue
        if any(
            token in label
            for token in (
                "stylesheet",
                "load_qss",
                "render_qss",
                "palette",
                "build_replacements",
                "apply_stylesheet",
            )
        ):
            totals["styles"] += entry.ms
            continue
        totals["render"] += entry.ms

    for entry in related_io_entries:
        totals["red"] += entry.ms

    return totals


def _top_category(totals: dict[str, float]) -> tuple[str, float]:
    top_name = "render"
    top_value = -1.0
    for name in ("render", "styles", "animation", "red"):
        value = totals.get(name, 0.0)
        if value > top_value:
            top_name = name
            top_value = value
    return top_name, max(top_value, 0.0)


def _write_theme_toggle_report(entries: list[PerfEntry], top: int, out: TextIO) -> int:
    if not entries:
        out.write("no performance entries found\n")
        return 1

    theme_app_entries = _theme_app_entries(entries)
    theme_perf_entries = _theme_perf_entries(entries)
    if not theme_app_entries and not theme_perf_entries:
        out.write("no theme toggle performance entries found\n")
        return 1

    request_ids = _theme_request_ids(theme_app_entries)
    related_io_entries = _related_io_entries(entries, request_ids)
    category_totals = _category_breakdown(theme_app_entries, related_io_entries)
    top_category, top_category_ms = _top_category(category_totals)

    app_count = len([entry for entry in entries if entry.source == "app"])
    theme_count = len([entry for entry in entries if entry.source == "theme"])
    out.write(f"parsed lines: perf={app_count} theme-perf={theme_count}\n")
    out.write(f"theme request ids: {len(request_ids)}\n")
    out.write("\n")

    desktop_e2e = sorted(
        entry.ms for entry in theme_app_entries if entry.label == "desktop.theme.toggle.end_to_end"
    )
    if desktop_e2e:
        out.write("Desktop theme toggle end-to-end:\n")
        out.write(
            f"- n={len(desktop_e2e)} p50={_percentile(desktop_e2e, 0.50):.2f}ms "
            f"p95={_percentile(desktop_e2e, 0.95):.2f}ms max={desktop_e2e[-1]:.2f}ms\n"
        )
        out.write("\n")

    theme_e2e = sorted(
        entry.ms for entry in theme_perf_entries if entry.label == "main.toggle_theme.end_to_end"
    )
    if theme_e2e:
        out.write("Theme cycle end-to-end:\n")
        out.write(
            f"- n={len(theme_e2e)} p50={_percentile(theme_e2e, 0.50):.2f}ms "
            f"p95={_percentile(theme_e2e, 0.95):.2f}ms max={theme_e2e[-1]:.2f}ms\n"
        )
        out.write("\n")

    out.write(f"Likely bottleneck: {top_category} ({top_category_ms:.2f}ms accumulated)\n")
    out.write("Category totals:\n")
    for name in ("render", "styles", "animation", "red"):
        out.write(f"- {name}: {category_totals[name]:.2f}ms\n")

    if theme_app_entries:
        out.write("\n")
        out.write("Slowest app_perf theme labels by p95:\n")
        for row in _format_rows(_stats_rows(theme_app_entries), top=top):
            out.write(f"{row}\n")

    if theme_perf_entries:
        out.write("\n")
        out.write("Slowest theme-perf labels by p95:\n")
        for row in _format_rows(_stats_rows(theme_perf_entries), top=top):
            out.write(f"{row}\n")

    broadcast_rows = _broadcast_group_rows(theme_app_entries)
    if broadcast_rows:
        out.write("\n")
        out.write("Hot broadcast groups:\n")
        for root_type, count, mean, p95, vmax in broadcast_rows[:top]:
            out.write(
                f"- {root_type}: n={count} mean={mean:.2f}ms p95={p95:.2f}ms max={vmax:.2f}ms\n"
            )

    if related_io_entries:
        out.write("\n")
        out.write("Related network/query activity:\n")
        for row in _format_rows(_stats_rows(related_io_entries), top=top):
            out.write(f"{row}\n")
    else:
        out.write("\n")
        out.write("Related network/query activity:\n")
        out.write("- none tied to theme request ids\n")

    return 0


def summarize(path: pathlib.Path, top: int, out: TextIO | None = None) -> int:
    stream = out or sys.stdout
    if not path.exists():
        stream.write(f"log not found: {path}\n")
        return 1

    entries = _parse_entries(path.read_text(encoding="utf-8", errors="ignore"))
    stream.write(f"source: {path}\n")
    return _write_theme_toggle_report(entries, top, stream)


def build_report(text: str, top: int = 25) -> tuple[int, str]:
    stream = io.StringIO()
    code = _write_theme_toggle_report(_parse_entries(text), top, stream)
    return code, stream.getvalue()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Summarize [perf] and [theme-perf] traces for theme toggle analysis"
    )
    parser.add_argument(
        "--log-path",
        type=pathlib.Path,
        default=_default_log_path(),
        help="Path to app.log",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=25,
        help="How many rows to show per section",
    )
    args = parser.parse_args()
    return summarize(args.log_path, args.top)


if __name__ == "__main__":
    raise SystemExit(main())
