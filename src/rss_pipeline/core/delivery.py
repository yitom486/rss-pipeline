"""One pass over a finite queue. Ambiguous sends must never be blindly replayed."""
from .domain import DeliveryError
from .ports import DeliveryStore, Publisher


def deliver(store: DeliveryStore, publisher: Publisher):
    for item_id in store.pending():
        item = store.claim(item_id)
        if item is None:
            continue
        try:
            receipt = publisher.send(item)
        except DeliveryError as error:
            store.failed(item_id, 'unknown' if error.uncertain else 'failed', str(error))
        else:
            store.sent(item_id, receipt)
