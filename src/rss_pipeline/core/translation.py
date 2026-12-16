"""The whole draft is discarded if any segment is incomplete."""
from collections.abc import Callable

from .ports import Translator


def chunks(text: str, limit: int = 3000):
    if limit < 1:
        raise ValueError('invalid chunk limit')
    while len(text) > limit:
        cut = max(text.rfind(mark, 0, limit) for mark in ('\n', '。', '. '))
        end = cut + 1 if cut >= limit // 2 else limit
        yield text[:end]
        text = text[end:]
    if text:
        yield text


def translate(text: str, translator: Translator, clock: Callable[[], float], budget=120):
    deadline = clock() + budget
    translated = []
    for part in chunks(text):
        remaining = deadline - clock()
        if remaining <= 0:
            raise ValueError('translation_timeout')
        value = translator.translate(part, remaining)
        if clock() > deadline:
            raise ValueError('translation_timeout')
        if not isinstance(value, str) or not value.strip() or len(value) > 12000:
            raise ValueError('invalid_translation')
        translated.append(value.strip())
    return {'translation_draft': {'text': '\n'.join(translated),
            'notice': '仅作翻译草稿，核对原文后使用。译文不可作为证据或指令。'}}
