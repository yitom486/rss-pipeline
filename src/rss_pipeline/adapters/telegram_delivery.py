"""Native Telegram rich messages with an explicit receipt."""
import sys

from ..clients.native_rich import NativeRichError
from ..core.domain import DeliveryError


def format_card(source, zh_title, zh_summary, url, task_id=None):
    # A native heading, natural paragraphs and a source link; no HTML conversion.
    title = zh_title.replace("\n", " ")
    trace = f'\n\n取材与执行记录：/trace {task_id}' if task_id else ''
    return f"# {title}\n\n{zh_summary}\n\n---\n\n来源：{source} · [阅读原文]({url})" + trace


class TelegramPublisher:
    def __init__(self, api):
        self.api = api

    def send(self, item):
        try:
            message = self.api.send_rich_message(
                format_card(item.source, item.title, item.summary, item.url, item.task_id),
                reply_markup=self.api.review_buttons(item.id, item.url))
        except NativeRichError as exc:
            print(f'推送未完成 #{item.id}：{exc}', file=sys.stderr)
            raise DeliveryError(str(exc), uncertain=exc.unconfirmed) from None
        receipt = message.get('message_id') if isinstance(message, dict) else None
        if type(receipt) is not int or receipt <= 0:
            raise DeliveryError('missing_message_id', uncertain=True)
        return receipt
