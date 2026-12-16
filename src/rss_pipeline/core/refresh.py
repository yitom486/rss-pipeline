"""Collect in any completion order; give duplicate URLs to the first configured source."""
from collections.abc import Sequence

from .domain import Source, SourceResult
from .ports import History, Sources


def refresh(sources: Sequence[Source], reader: Sources, history: History | None) -> list[SourceResult]:
    fetched = {result.source: result for result in reader.read(sources)}
    urls = {story.url for result in fetched.values() for story in result.stories}
    seen = history.known(urls) if history is not None and urls else set()
    results = []
    for source in sources:
        result = fetched[source]
        unique = []
        for story in result.stories:
            if story.url not in seen:
                seen.add(story.url)
                unique.append(story)
        results.append(SourceResult(source, tuple(unique), result.failed))
    return results
