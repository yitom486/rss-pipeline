"""One revision in, one validated edition out. Never hold a write lock during inference."""
from .domain import AIError, Edition
from .ports import Editor, EditionStore, Researcher


def edit(item: dict, material: str, scope: str, now: int, *,
         research: Researcher | None, editor: Editor, store: EditionStore) -> bool:
    item['material'] = material
    item['input_scope'] = scope
    # Agent-managed evidence is collected in the same model turn as the article.
    evidence = (research(item, material) if research is not None else
                {'status': 'agent_managed', 'names': [], 'sources': [], 'checks': []})
    if evidence.get('status') == 'rate_limited':
        raise AIError(evidence['error'], evidence.get('retry_after'))
    if not store.current(item):
        return False
    item['research'] = evidence
    content, usage, model = editor(item, material, scope)
    edition = Edition(content, usage, model, item.get('research') if research is None else None)
    return store.publish(item, edition, now)
