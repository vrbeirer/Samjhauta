from collections.abc import Iterator
from contextlib import contextmanager
from time import monotonic

from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    ConsoleSpanExporter,
    SimpleSpanProcessor,
    SpanExporter,
)
from opentelemetry.trace import Span, StatusCode, Tracer


def application_tracer(exporter: SpanExporter) -> Tracer:
    provider = TracerProvider(resource=Resource({"service.name": "samjhauta"}))
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    return provider.get_tracer("samjhauta")


tracer = application_tracer(ConsoleSpanExporter())


@contextmanager
def traced(name: str, **attributes: str | int) -> Iterator[Span]:
    started = monotonic()
    with tracer.start_as_current_span(
        name,
        attributes=attributes,
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        try:
            yield span
        except BaseException:
            span.set_status(StatusCode.ERROR)
            raise
        finally:
            span.set_attribute("elapsed_ms", round((monotonic() - started) * 1000))
