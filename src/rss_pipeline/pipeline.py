"""Hourly source collection and native-rich delivery with durable retry state."""
import fcntl
import json
from pathlib import Path
import threading
from . import config, db, codex_agent
from .clients import telegram
from .core.delivery import deliver
from .adapters.sqlite_delivery import DeliveryStore
from .adapters.telegram_delivery import TelegramPublisher, format_card

_delivery_lock = threading.Lock()


def _deliver():
    # Codex can invoke several queue tools concurrently; sending stays serial.
    with _delivery_lock:
        return _deliver_serial()


def _deliver_serial():
    with db.conn() as connection:
        deliver(DeliveryStore(connection), TelegramPublisher(telegram))


def run():
    db.init()
    lock_path = Path(config.DB_PATH).with_suffix('.run.lock')
    with lock_path.open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {'new_items': 0, 'busy': True}
        db.recover_tasks('定时资讯采集')
        _deliver()
        try:
            result = codex_agent.collect_news(config.TELEGRAM_CHAT_ID, on_queued=_deliver)
        finally:
            _deliver()
        print(json.dumps(result, ensure_ascii=False), flush=True)
        return result


def main():
    run()


if __name__ == '__main__':
    main()
