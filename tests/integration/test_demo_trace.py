"""Milestone 8: a demo run produces explained, SSE-delivered alerts with a full trace.

Runs ``python -m xtactician.demo`` in a subprocess (it owns the global tracer provider) at
max speed with FakeLLM and HashEmbedder, then rebuilds each alert's trace from the JSONL
spans.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.requires_data]
MATCH = 3754251
CHAIN = [
    "replay.publish",
    "stream.process",
    "alert.persist",
    "alert.explain",
    "retrieval.plan",
    "generate.answer",
    "llm.generate",
    "alert.publish",
    "sse.deliver",
]


def test_demo_run_has_full_alert_traces(tmp_path: Path, real_data_dir: Path) -> None:
    env = {
        **os.environ,
        "XT_TRACE_DIR": str(tmp_path / "traces"),
        "XT_LANGFUSE_PUBLIC_KEY": "",
        "XT_LANGFUSE_SECRET_KEY": "",
    }
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "xtactician.demo",
            "--match-id",
            str(MATCH),
            "--speed",
            "max",
            "--llm",
            "fake",
            "--embedder",
            "hash",
            "--port",
            "8765",
            "--results-dir",
            str(tmp_path),
            "--exit-when-done",
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert proc.returncode == 0, proc.stderr[-3000:]
    results = json.loads((tmp_path / f"demo-{MATCH}-max.json").read_text())
    assert results["alerts"] >= 1 and results["alerts_explained"] == results["alerts"]
    assert results["alerts_delivered_sse"] == results["alerts"]

    spans = [
        json.loads(x)
        for x in (tmp_path / "traces" / "xtactician-demo.jsonl").read_text().splitlines()
    ]
    by_trace: dict[str, list[dict[str, object]]] = defaultdict(list)
    for s in spans:
        by_trace[str(s["trace_id"])].append(s)
    alert_traces = [t for t in by_trace.values() if any(s["name"] == "sse.deliver" for s in t)]
    assert len(alert_traces) == results["alerts"]
    for t in alert_traces:
        names = {str(s["name"]) for s in t}
        assert set(CHAIN) <= names, set(CHAIN) - names
        ids = {s["span_id"] for s in t}
        roots = [s for s in t if s["parent_id"] is None or s["parent_id"] not in ids]
        assert [r["name"] for r in roots] == [
            "replay.publish"
        ]  # one connected tree, rooted at ingestion
        gen = next(s for s in t if s["name"] == "llm.generate")
        assert gen["attributes"]["langfuse.observation.type"] == "generation"  # type: ignore[index]
