from contextvars import ContextVar, Token

_idem_key: ContextVar[str | None] = ContextVar("pysideq.idem_key", default=None)
_hdr_name: ContextVar[str] = ContextVar("pysideq.idem_hdr_name", default="Idempotency-Key")


def set_idempotency(
    key: str | None, header_name: str | None = None
) -> tuple[Token[str | None], Token[str]]:
    tok_key: Token[str | None] = _idem_key.set(key)
    tok_hdr: Token[str] = _hdr_name.set(header_name if header_name is not None else _hdr_name.get())
    return tok_key, tok_hdr


def reset_idempotency(tok_key: Token[str | None], tok_hdr: Token[str]) -> None:
    _idem_key.reset(tok_key)
    _hdr_name.reset(tok_hdr)


def current_idempotency_header() -> dict[str, str]:
    key = _idem_key.get()
    if not key:
        return {}
    return {_hdr_name.get(): key}
