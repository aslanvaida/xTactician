"""Central configuration: data location, competition, temporal splits, service URLs.

All values can be overridden by environment variables prefixed ``XT_`` (see ``.env.example``).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Split = Literal["train", "dev", "test"]


class MatchweekRange(BaseModel):
    first: int = Field(ge=1, le=38)
    last: int = Field(ge=1, le=38)

    @model_validator(mode="after")
    def _ordered(self) -> MatchweekRange:
        if self.first > self.last:
            raise ValueError(f"first ({self.first}) > last ({self.last})")
        return self

    def __contains__(self, match_week: object) -> bool:
        return isinstance(match_week, int) and self.first <= match_week <= self.last


class Splits(BaseModel):
    """Temporal split by StatsBomb ``match_week`` (the brief's "matchday").

    train: fit xT, tune thresholds/baselines. dev: dev replays. test: held-out golden scenarios.
    Note: ``match_week`` is not strictly date-ordered for rescheduled fixtures (see
    docs/DATA_NOTES.md section 0); point-in-time filtering always uses ``match_date``.
    """

    train: MatchweekRange = MatchweekRange(first=1, last=19)
    dev: MatchweekRange = MatchweekRange(first=20, last=24)
    test: MatchweekRange = MatchweekRange(first=25, last=38)

    @model_validator(mode="after")
    def _partition(self) -> Splits:
        weeks: list[int] = []
        for r in (self.train, self.dev, self.test):
            weeks.extend(range(r.first, r.last + 1))
        if sorted(weeks) != list(range(1, 39)):
            raise ValueError("splits must partition match weeks 1..38 without overlap")
        if not (self.train.last < self.dev.first and self.dev.last < self.test.first):
            raise ValueError("splits must be ordered train < dev < test")
        return self

    def split_of(self, match_week: int) -> Split:
        if match_week in self.train:
            return "train"
        if match_week in self.dev:
            return "dev"
        if match_week in self.test:
            return "test"
        raise ValueError(f"match_week {match_week} outside 1..38")


class StreamSettings(BaseModel):
    """Event-time windows and streaming knobs (all durations are match-clock time)."""

    window_sizes_min: tuple[int, ...] = (5, 15)
    hop_seconds: int = 60
    summary_every_seconds: int = 300
    hot_retention_seconds: int = 15 * 60  # windows ending earlier than now - this are evicted
    topic_prefix: str = "xt.events"
    dlq_prefix: str = "xt.dlq"
    consumer_batch: int = 500
    freshness_log_dir: Path = Path("logs/freshness")


class DetectorSettings(BaseModel):
    """Detector thresholds. Tuned on the train split (weeks 1-19), see ADR-014."""

    flank_window_seconds: int = 600
    flank_z_threshold: float = 4.5
    flank_min_value: float = 0.10  # minimum xT conceded in the window (absolute floor)
    flank_min_baseline_segments: int = 27  # ~3 prior matches of full 10-minute segments
    cooldown_seconds: int = 300


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="XT_", env_file=".env", extra="ignore", env_nested_delimiter="__"
    )

    data_dir: Path = Path("data/raw")
    competition_name: str = "Premier League"
    season_name: str = "2015/2016"
    splits: Splits = Splits()
    stream: StreamSettings = StreamSettings()
    detectors: DetectorSettings = DetectorSettings()
    xt_artifact: Path = Path("artifacts/xt/xt-v1.json")

    kafka_bootstrap: str = "127.0.0.1:19092"
    redis_url: str = "redis://localhost:6379/0"
    postgres_dsn: str = "postgresql://xt:xt@localhost:5432/xtactician"

    llm_provider: Literal["anthropic", "fake"] = "anthropic"
    llm_model: str = "claude-haiku-5-5"
    llm_effort: Literal["low", "medium", "high"] = "low"
    llm_timeout_s: float = 2.0
    answer_budget_s: float = 3.0
    embedder: Literal["bge", "hash"] = "bge"

    # observability: spans always go to a JSONL file; also to Langfuse (OTLP) when keys are set
    trace_dir: Path = Path("logs/traces")
    langfuse_host: str = "http://localhost:3000"
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_project_id: str = "xtactician-dev"
    dev_chaos: bool = False  # XT_DEV_CHAOS=1 enables POST /api/dev/chaos/llm


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
