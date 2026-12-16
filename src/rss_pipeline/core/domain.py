"""Value types shared by the application and its adapters."""
from dataclasses import dataclass
from enum import StrEnum


class Intake(StrEnum):
    LOCAL = 'local'
    PUSH = 'push'
    HYBRID = 'hybrid'


@dataclass(frozen=True, slots=True)
class Source:
    name: str
    route: str
    limit: int


@dataclass(frozen=True, slots=True)
class Story:
    title: str
    url: str
    description: str


@dataclass(frozen=True, slots=True)
class SourceResult:
    source: Source
    stories: tuple[Story, ...] = ()
    failed: bool = False


@dataclass(frozen=True, slots=True)
class QueueRequest:
    mode: Intake
    limit: int
    now: int
    channel: str = 'all'
    min_score: int = 55

    def __post_init__(self):
        if self.channel not in ('all', 'anime', 'events') or self.limit < 0:
            raise ValueError('invalid queue request')


@dataclass(frozen=True, slots=True)
class Digest:
    id: int
    source: str
    title: str
    summary: str
    url: str
    task_id: int | None


class DeliveryError(Exception):
    def __init__(self, reason: str, *, uncertain: bool):
        super().__init__(reason)
        self.uncertain = uncertain
