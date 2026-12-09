"""Langfuse tracing behind one small facade.

The rest of the service calls `get_tracer()` and never the Langfuse SDK, so a different SDK
version changes only this module. Without keys (tests, CI, local runs) or with
`LANGFUSE_TRACING_ENABLED=false` the tracer is a `NullTracer`: nothing is imported from the SDK,
no thread is started, and no request leaves the process.

    with tracer.trace("assistant.ask", request_id=rid) as root:
        with tracer.span("router", input={...}) as span:
            span.update(output={...})

Tracing never breaks a request: every SDK call is guarded, and an error inside the SDK is logged
and dropped. An exception raised by the traced code itself passes through unchanged.

Privacy has two layers. Data is cleaned by `mask_data` before it is handed to the SDK: fields known
to hold a customer name are replaced, names read from FS results for the current request are
removed from text (`remember_names`), and order codes, phone numbers, and e-mail addresses are
replaced by pattern (`mask_text`). `mask_otel_spans` then repeats the pattern step on every span
at export. Question, chat, prompt, and reply text is sent only when `LANGFUSE_CAPTURE_TEXT` is
on; otherwise only its length is.
"""

import re
import sys
from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractContextManager, ExitStack, contextmanager, nullcontext
from contextvars import ContextVar
from typing import Any, Protocol

from app.config import Settings
from app.logger import logger

NAME_PLACEHOLDER = "[pelanggan]"
HIDDEN_PLACEHOLDER = "[disembunyikan]"
MAX_ATTRIBUTE_CHARS = 200  # Langfuse limit for propagated metadata values

ORDER_CODE = re.compile(r"\bord[- ]?\d{6}[- ]\d+", re.IGNORECASE)
PHONE = re.compile(r"(?<![\w-])(?:\+?62|0)8\d(?:[ -]?\d){7,10}(?!\d)")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# A name inside JSON text, e.g. the facts of an LLM prompt: "customer_short": "Rani S."
JSON_NAME = re.compile(r'("(?:customer_name|customer_short|customer|pelanggan)"\s*:\s*)"[^"]*"', re.IGNORECASE)
NAME_KEYS = frozenset({"customer_name", "customer_short", "customer", "pelanggan"})
SECRET_KEY = re.compile(r"authorization|(?<![a-z])token(?![a-z])|api[_-]?key|secret|password", re.IGNORECASE)
# Span attributes that carry user data; ids and timestamps are left alone.
MASKED_ATTRIBUTE_PREFIXES = (
    "langfuse.observation.input",
    "langfuse.observation.output",
    "langfuse.observation.metadata",
    "langfuse.observation.status_message",
    "langfuse.trace.input",
    "langfuse.trace.output",
    "langfuse.trace.metadata",
    "gen_ai.",
)

_known_names: ContextVar[tuple[str, ...]] = ContextVar("known_names", default=())


def remember_names(*names: str | None) -> None:
    """Customer names met while answering the current request; `mask_text` removes them from text.

    Both the name as given ("Rani S.") and its first word are removed. Call it as soon as a name
    is known, before any text is handed to the tracer.
    """
    kept = list(_known_names.get())
    for name in names:
        if not name or not name.strip():
            continue
        name = name.strip()
        for variant in (name, name.split()[0]):
            if len(variant) >= 3 and variant not in kept:
                kept.append(variant)
    _known_names.set(tuple(kept))


def mask_text(text: str) -> str:
    """`text` without order codes, phone numbers, e-mail addresses, and the remembered names."""
    text = JSON_NAME.sub(rf'\1"{NAME_PLACEHOLDER}"', text)
    text = ORDER_CODE.sub("ORD-XXXXXX-N", text)
    text = PHONE.sub("[telepon]", text)
    text = EMAIL.sub("[email]", text)
    names = sorted(_known_names.get(), key=len, reverse=True)
    if names:
        pattern = "|".join(re.escape(name) for name in names)
        text = re.sub(rf"(?<!\w)(?:{pattern})(?!\w)", NAME_PLACEHOLDER, text, flags=re.IGNORECASE)
    return text


def mask_data(value: Any) -> Any:
    """`value` with `mask_text` applied to every string, name fields replaced by a placeholder, and
    secret-looking fields hidden. Dicts and lists are copied; other types are returned as they are.
    """
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, Mapping):
        return {key: _mask_field(str(key), item) for key, item in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [mask_data(item) for item in value]
    return value


def _mask_field(key: str, value: Any) -> Any:
    if SECRET_KEY.search(key):
        return HIDDEN_PLACEHOLDER
    if key.lower() in NAME_KEYS and value:
        return NAME_PLACEHOLDER
    return mask_data(value)


def mask_otel_spans(*, params: Any) -> Any:
    """Export-stage hook of the Langfuse client: `mask_text` on the user-data attributes of each span.

    Runs on the exporter thread, so it only applies patterns; names known to a request were
    already removed when the data was handed over. Spans that need no change are left out.
    """
    from langfuse.types import MaskOtelSpansResult, OtelSpanPatch

    patches = {}
    for identifier, span in params.spans.items():
        changes = {}
        for key, value in span.attributes.items():
            if isinstance(value, str) and key.startswith(MASKED_ATTRIBUTE_PREFIXES):
                masked = mask_text(value)
                if masked != value:
                    changes[key] = masked
        if changes:
            patches[identifier] = OtelSpanPatch(set_attributes=changes)
    return MaskOtelSpansResult(span_patches=patches)


class Observation(Protocol):
    """A trace, span, or generation that is open; `update` adds data to it."""

    def update(self, **fields: Any) -> None:
        """Sets input, output, metadata, level, status_message (and usage_details, model_parameters
        on a generation); fields that are None are ignored.
        """
        ...


class _NullObservation:
    def update(self, **fields: Any) -> None:
        return None


NULL_OBSERVATION = _NullObservation()


class Tracer(Protocol):
    def trace(
        self, name: str, *, request_id: str, input: Any = None, tags: tuple[str, ...] = ()
    ) -> AbstractContextManager[Observation]:
        """Root of one request; its Langfuse trace id is derived from `request_id`."""
        ...

    def span(self, name: str, *, input: Any = None) -> AbstractContextManager[Observation]: ...

    def generation(
        self, name: str, *, model: str, input: Any = None,
        model_parameters: dict[str, Any] | None = None, metadata: dict[str, Any] | None = None,
    ) -> AbstractContextManager[Observation]:
        """One LLM call; Langfuse measures its latency from entry to exit."""
        ...

    def score(self, request_id: str, name: str, value: float, comment: str | None = None) -> None:
        """Attaches a score to the trace of `request_id`."""
        ...

    def describe_text(self, key: str, text: str) -> dict[str, Any]:
        """`{key}_chars` and, when text capture is on, `key` with the masked text."""
        ...

    def shutdown(self) -> None:
        """Sends what is buffered and stops the background threads."""
        ...


class NullTracer:
    """Does nothing; used whenever Langfuse is not configured."""

    def trace(self, name: str, *, request_id: str, input: Any = None, tags: tuple[str, ...] = ()):
        return nullcontext(NULL_OBSERVATION)

    def span(self, name: str, *, input: Any = None):
        return nullcontext(NULL_OBSERVATION)

    def generation(self, name: str, *, model: str, input: Any = None,
                   model_parameters: dict[str, Any] | None = None, metadata: dict[str, Any] | None = None):
        return nullcontext(NULL_OBSERVATION)

    def score(self, request_id: str, name: str, value: float, comment: str | None = None) -> None:
        return None

    def describe_text(self, key: str, text: str) -> dict[str, Any]:
        return {}

    def shutdown(self) -> None:
        return None


class _LangfuseObservation:
    def __init__(self, observation: Any):
        self._observation = observation

    def update(self, **fields: Any) -> None:
        values = {key: mask_data(value) for key, value in fields.items() if value is not None}
        try:
            self._observation.update(**values)
        except Exception as error:  # noqa: BLE001 - tracing must not break a request
            logger.warning(f"Langfuse update failed: {type(error).__name__}")


class LangfuseTracer:
    """Tracer on a Langfuse client; every SDK call is guarded."""

    def __init__(self, client: Any, capture_text: bool = False):
        self._client = client
        self._capture_text = capture_text

    def trace(self, name: str, *, request_id: str, input: Any = None, tags: tuple[str, ...] = ()):
        def open_trace():
            from langfuse import propagate_attributes

            stack = ExitStack()
            try:
                observation = stack.enter_context(self._client.start_as_current_observation(
                    as_type="span", name=name, input=mask_data(input),
                    trace_context={"trace_id": self._trace_id(request_id)},
                ))
                stack.enter_context(propagate_attributes(
                    trace_name=name, tags=list(tags), metadata={"request_id": request_id[:MAX_ATTRIBUTE_CHARS]},
                ))
            except BaseException:
                stack.close()
                raise
            return stack, observation

        return self._guarded(open_trace)

    def span(self, name: str, *, input: Any = None):
        return self._guarded(lambda: self._open("span", name, input=mask_data(input)))

    def generation(self, name: str, *, model: str, input: Any = None,
                   model_parameters: dict[str, Any] | None = None, metadata: dict[str, Any] | None = None):
        return self._guarded(lambda: self._open(
            "generation", name, input=mask_data(input), model=model,
            model_parameters=model_parameters, metadata=mask_data(metadata),
        ))

    def score(self, request_id: str, name: str, value: float, comment: str | None = None) -> None:
        try:
            self._client.create_score(
                trace_id=self._trace_id(request_id), name=name, value=value, comment=comment,
                score_id=f"{request_id}-{name}",
            )
        except Exception as error:  # noqa: BLE001
            logger.warning(f"Langfuse score failed: {type(error).__name__}")

    def describe_text(self, key: str, text: str) -> dict[str, Any]:
        described: dict[str, Any] = {f"{key}_chars": len(text)}
        if self._capture_text:
            described[key] = mask_text(text)
        return described

    def shutdown(self) -> None:
        try:
            self._client.shutdown()
        except Exception as error:  # noqa: BLE001
            logger.warning(f"Langfuse shutdown failed: {type(error).__name__}")

    def _trace_id(self, request_id: str) -> str:
        return self._client.create_trace_id(seed=request_id)

    def _open(self, as_type: str, name: str, **fields: Any):
        manager = self._client.start_as_current_observation(
            as_type=as_type, name=name, **{key: value for key, value in fields.items() if value is not None}
        )
        return manager, manager.__enter__()

    @contextmanager
    def _guarded(self, opener: Callable[[], tuple[Any, Any]]) -> Iterator[Observation]:
        """Opens an observation with `opener` (returns its context manager and the observation) and
        closes it afterwards. A failure of the SDK yields a no-op observation; an exception raised
        by the body is passed to the SDK and re-raised.
        """
        try:
            manager, observation = opener()
        except Exception as error:  # noqa: BLE001
            logger.warning(f"Langfuse could not open an observation: {type(error).__name__}")
            yield NULL_OBSERVATION
            return
        try:
            yield _LangfuseObservation(observation)
        except BaseException:
            self._close(manager, *sys.exc_info())
            raise
        self._close(manager, None, None, None)

    @staticmethod
    def _close(manager: Any, *exc_info: Any) -> None:
        try:
            manager.__exit__(*exc_info)
        except Exception as error:  # noqa: BLE001
            logger.warning(f"Langfuse could not close an observation: {type(error).__name__}")


def build_tracer(settings: Settings) -> Tracer:
    """`LangfuseTracer` when both keys are set and tracing is not switched off, else `NullTracer`.

    Never raises: a client that cannot be built is logged and replaced by the `NullTracer`.
    """
    public_key = (settings.langfuse_public_key or "").strip()
    secret_key = settings.langfuse_secret_key.get_secret_value().strip() if settings.langfuse_secret_key else ""
    if not (public_key and secret_key and settings.langfuse_tracing_enabled):
        return NullTracer()
    try:
        from langfuse import Langfuse

        client = Langfuse(
            public_key=public_key,
            secret_key=secret_key,
            base_url=settings.langfuse_base_url or None,
            environment=settings.langfuse_environment or None,
            sample_rate=settings.langfuse_sample_rate,
            mask_otel_spans=mask_otel_spans,
        )
    except Exception as error:  # noqa: BLE001
        logger.error(f"Langfuse client could not be built, tracing is off: {type(error).__name__}")
        return NullTracer()
    return LangfuseTracer(client, capture_text=settings.langfuse_capture_text)


_tracer: Tracer = NullTracer()


def get_tracer() -> Tracer:
    """The tracer of this process; a `NullTracer` until `configure_tracing` runs."""
    return _tracer


def set_tracer(tracer: Tracer) -> None:
    global _tracer
    _tracer = tracer


def configure_tracing(settings: Settings) -> Tracer:
    """Builds the tracer from `settings` and makes it the tracer of this process."""
    tracer = build_tracer(settings)
    set_tracer(tracer)
    logger.info(f"Tracing: {'Langfuse' if isinstance(tracer, LangfuseTracer) else 'off'}")
    return tracer
