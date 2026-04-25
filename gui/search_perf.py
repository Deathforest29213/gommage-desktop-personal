import logging
from dataclasses import dataclass, field
from time import perf_counter

log = logging.getLogger("gui.search_perf")


@dataclass
class _SearchPerfCycle:
    cycle_id: int
    term: str
    input_at: float
    debounce_started_at: float | None = None
    debounce_fired_at: float | None = None
    request_started_at: float | None = None
    apply_started_at: float | None = None
    metadata: dict[str, object] = field(default_factory=dict)


def _format_metadata(metadata: dict[str, object]) -> str:
    parts: list[str] = []
    for key, value in metadata.items():
        if value is None:
            continue
        parts.append(f"{key}={value!r}")
    return " ".join(parts)


class SearchPerfTracker:
    def __init__(self, tab_name: str) -> None:
        self._tab_name = tab_name
        self._next_cycle_id = 0
        self._pending_cycle: _SearchPerfCycle | None = None
        self._active_cycle: _SearchPerfCycle | None = None

    def on_input_changed(self, text: str) -> None:
        term = (text or "").strip()
        now = perf_counter()
        cycle = self._pending_cycle
        if cycle is None or cycle.term != term:
            self._next_cycle_id += 1
            cycle = _SearchPerfCycle(cycle_id=self._next_cycle_id, term=term, input_at=now)
            self._pending_cycle = cycle
        cycle.debounce_started_at = now

    def on_debounce_fired(self, text: str) -> None:
        term = (text or "").strip()
        now = perf_counter()
        cycle = self._pending_cycle
        if cycle is None or cycle.term != term:
            self._next_cycle_id += 1
            cycle = _SearchPerfCycle(cycle_id=self._next_cycle_id, term=term, input_at=now)
        cycle.debounce_fired_at = now
        self._active_cycle = cycle
        self._pending_cycle = None

    def mark_request_started(self, **metadata: object) -> None:
        cycle = self._active_cycle
        if cycle is None:
            return
        cycle.request_started_at = perf_counter()
        cycle.apply_started_at = None
        cycle.metadata.update(metadata)

    def mark_apply_started(self, **metadata: object) -> None:
        cycle = self._active_cycle
        if cycle is None:
            return
        cycle.apply_started_at = perf_counter()
        cycle.metadata.update(metadata)

    def update_metadata(self, **metadata: object) -> None:
        cycle = self._active_cycle
        if cycle is None:
            return
        cycle.metadata.update(metadata)

    def finish(
        self,
        *,
        result: str,
        rows: int | None = None,
        total: int | None = None,
        **metadata: object,
    ) -> None:
        cycle = self._active_cycle
        if cycle is None:
            return
        now = perf_counter()
        merged_metadata = dict(cycle.metadata)
        merged_metadata.update(metadata)
        debounce_started_at = cycle.debounce_started_at or cycle.input_at
        debounce_fired_at = cycle.debounce_fired_at or now
        apply_started_at = cycle.apply_started_at or now
        request_started_at = cycle.request_started_at
        debounce_ms = max(0.0, (debounce_fired_at - debounce_started_at) * 1000.0)
        request_ms = (
            max(0.0, (apply_started_at - request_started_at) * 1000.0)
            if request_started_at is not None
            else 0.0
        )
        apply_ms = max(0.0, (now - apply_started_at) * 1000.0)
        total_ms = max(0.0, (now - cycle.input_at) * 1000.0)
        metadata_text = _format_metadata(merged_metadata)
        suffix = f" {metadata_text}" if metadata_text else ""
        log.info(
            "[search-perf] tab=%s cycle=%s result=%s term=%r debounce_ms=%.1f request_ms=%.1f apply_ms=%.1f total_ms=%.1f rows=%s total=%s%s",
            self._tab_name,
            cycle.cycle_id,
            result,
            cycle.term,
            debounce_ms,
            request_ms,
            apply_ms,
            total_ms,
            rows if rows is not None else "-",
            total if total is not None else "-",
            suffix,
        )
        self._active_cycle = None

    def clear(self) -> None:
        self._pending_cycle = None
        self._active_cycle = None
