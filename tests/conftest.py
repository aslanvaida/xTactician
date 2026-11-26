from __future__ import annotations

from pathlib import Path

import pytest

from xtactician.config import get_settings


@pytest.fixture(scope="session")
def real_data_dir() -> Path:
    """The downloaded StatsBomb data; tests using it skip when it is absent (e.g. CI)."""
    d = get_settings().data_dir
    if not (d / "competitions.json").exists():
        pytest.skip(f"StatsBomb data not found in {d}; run `make data`")
    return d


@pytest.fixture(scope="session")
def _span_store():  # type: ignore[no-untyped-def]
    """One global tracer provider for the test session (OpenTelemetry allows only one)."""
    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    return exporter


@pytest.fixture
def spans(_span_store):  # type: ignore[no-untyped-def]
    _span_store.clear()
    return _span_store
