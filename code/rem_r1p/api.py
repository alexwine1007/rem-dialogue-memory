"""Portable integration boundary; never dispatches network or model requests.

The host supplies authenticated ownership, chronologically available events,
and current context. This module exposes local retrieval and validation only.
"""
import copy
from pathlib import Path

from .core.store import MemoryStore
from .core.tokenizer import LocalTokenizer
from .core.r1_prepack import capture_parent, make_packet, verify_packet
from .core.engine import canonical, evidence_envelope

DATA = Path(__file__).resolve().parent / "data"
def _need(value, why):
    if not value:
        raise ValueError(why)


class RemMemory:
    """One authenticated owner; SQLite is a projection, not business authority.

    Supply all events available at query_clock, never future events. This frozen
    RC uses an 8192 reference-token evidence budget; this is not model capacity.
    Product must use the original exact-source binding schema for deduplication.
    Passing None safely disables base-context deduplication.
    """

    def __init__(self, database, owner_id, *, tokenizer_path=None):
        self.counter = LocalTokenizer(tokenizer_path or DATA / "tokenizer.json")
        self.store = MemoryStore(database, owner_id)

    def append(self, event):
        return self.store.append(event)

    def withdraw(self, event_id):
        return self.store.withdraw(event_id)

    def recall(self, question, *, query_clock, product=None):
        product = copy.deepcopy(product)
        carrier = capture_parent(self.store, self.counter, question, query_clock=query_clock)
        packet = make_packet(carrier, self.store, self.counter, product)
        return {"packet": packet, "carrier": carrier, "product": product,
                "augmentation_text": canonical(evidence_envelope(packet["evidence"]))}

    def validate(self, recalled):
        """Recheck immediately before use. Stale/retracted/tampered data raises."""
        verify_packet(recalled["packet"], recalled["carrier"], self.store,
                      self.counter, recalled["product"])
        _need(recalled["augmentation_text"] == canonical(evidence_envelope(recalled["packet"]["evidence"])),
              "augmentation_text_changed")
        return True

    def close(self):
        self.store.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
