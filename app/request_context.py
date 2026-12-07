"""Per-request values shared without passing them through every function call.

`request_id_var` is set by the assistant endpoint at the start of a request and read by the
LLM gate when it writes a metering line. `ContextVar` keeps one value per request even when
many requests run concurrently.
"""

from contextvars import ContextVar

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
