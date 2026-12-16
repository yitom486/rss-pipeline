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


class AIError(Exception):
    """Safe error code, never raw response bodies or credentials."""
    def __init__(self, code, retry_after=None):
        super().__init__(code)
        self.retry_after = retry_after


@dataclass(frozen=True, slots=True)
class Edition:
    content: dict
    usage: dict
    model: str
    evidence: dict | None


@dataclass(frozen=True, slots=True)
class SiteJob:
    event_id: str
    article_id: str
    version: int
    payload: str
    attempts: int
    lease_until: int


@dataclass(frozen=True, slots=True)
class SiteFailure:
    code: str
    retry_after: int = 0

    @property
    def shared(self):
        return (self.retry_after > 0 or self.code.startswith(('site_HTTP_3', 'site_HTTP_5'))
                or self.code in {'site_transport_error', 'site_HTTP_401', 'site_HTTP_403',
                                 'site_HTTP_404', 'site_HTTP_429'})
