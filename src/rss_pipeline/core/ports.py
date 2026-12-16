"""Outbound contracts. Implementations are provided by the caller."""
from collections.abc import Iterable, Sequence
from typing import Protocol

from .domain import Digest, Source, SourceResult


class QueueIndex(Protocol):
    def upstream(self, limit: int) -> list[str]: ...
    def ranked(self, channel: str, limit: int, *, since: int | None = None,
               before: int | None = None) -> list[str]: ...


class Sources(Protocol):
    def read(self, sources: Sequence[Source]) -> Iterable[SourceResult]: ...


class History(Protocol):
    def known(self, urls: set[str]) -> set[str]: ...


class Translator(Protocol):
    def translate(self, text: str, remaining: float) -> str: ...


class FeedOutput(Protocol):
    def write(self, channel: str, articles: list[dict]) -> None: ...


class Collector(Protocol):
    def fetch(self, source: dict) -> list[dict]: ...


class CollectionStore(Protocol):
    def last_check(self, name: str) -> tuple[int, str] | None: ...
    def save(self, name: str, now: int, retention: int, status: str, items: list[dict]) -> int: ...


class DeliveryStore(Protocol):
    def pending(self) -> Sequence[int]: ...
    def claim(self, item_id: int) -> Digest | None: ...
    def sent(self, item_id: int, receipt: int) -> None: ...
    def failed(self, item_id: int, state: str, reason: str) -> None: ...


class Publisher(Protocol):
    def send(self, item: Digest) -> int: ...
