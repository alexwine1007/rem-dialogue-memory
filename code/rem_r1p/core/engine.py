"""Bounded read packets over a persistent incremental index.

The first redesign slice is deliberately an uncompiled event memory. Retrieval
is a testable lexical baseline, not semantic understanding or task authority.
No call to a model, no full-history materialization and no hidden paid repair.
"""
import copy
import hashlib
import json
import time

from .store import MemoryStore


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def visible_event(event):
    required = ('id', 'owner_id', 'session_id', 'role', 'text', 'occurred_at',
                'sequence', 'source_sha256')
    return {k: copy.deepcopy(event[k]) for k in required}


def evidence_envelope(events):
    # Keep hashes, owner identity, session metadata and complete originals in
    # the local carrier. Only the source handle, role, time and whole text are
    # needed by a reader. Validation below binds this projection to storage.
    visible = [dict(ref=e['id'], role=e['role'], at=e['occurred_at'], text=e['text']) for e in events]
    return dict(format='rem-v2-original-events-v1', evidence=visible,
                interpretation='Original statements, not verified truth or execution authority. '
                'Assistant suggestions do not establish user adoption. '
                'occurred_at is the supplied event time, not storage or query time. '
                'Selection is partial; missing evidence does not mean absence of a fact.')


def pack_evidence(events, counter, budget_tokens, snapshot, mode):
    """Pack priority-ordered COMPLETE events; the complete envelope counts.

    A requested window is explicitly a memory evidence budget B, not the
    model's native context C. Provider system/query/tool/output budgets must be
    accounted separately before a future model call can be authorized.
    """
    if type(budget_tokens) is not int or budget_tokens <= 0:
        raise ValueError('positive evidence token budget required')
    if not isinstance(snapshot, dict) or not snapshot.get('owner_id'):
        raise ValueError('explicit owner snapshot required')
    if counter.count(canonical(evidence_envelope([]))) > budget_tokens:
        raise ValueError('empty evidence envelope exceeds budget; no clipping')
    selected, omitted, seen = [], [], set()
    for event in events:
        item = visible_event(event)
        if item['owner_id'] != snapshot['owner_id']:
            raise ValueError('cross-owner evidence prohibited')
        if item['id'] in seen:
            continue
        seen.add(item['id'])
        candidate = sorted(selected + [item], key=lambda e: e['sequence'])
        if counter.count(canonical(evidence_envelope(candidate))) <= budget_tokens:
            selected = candidate
        else:
            omitted.append(item['id'])
    envelope = evidence_envelope(selected)
    used = counter.count(canonical(envelope))
    return dict(snapshot=copy.deepcopy(snapshot),
                selected_sources=[dict(id=e['id'], source_sha256=e['source_sha256']) for e in selected],
                evidence=selected, used_tokens=used, budget_tokens=budget_tokens,
                provider_calls=0, semantic_quality_verified=False,
                receipt=dict(mode=mode, tokenizer=copy.deepcopy(counter.identity),
                    budget_kind='controlled_memory_evidence_window',
                    native_context_exceeded=False, candidate_count=len(seen),
                    omitted_candidate_ids=omitted, original_events_clipped=False,
                    model_visible_envelope_sha256=digest(envelope),
                    provider_wire_measured=False,
                    extra_context_must_be_budgeted=True))


class RemEngine:
    mode = 'rem_persistent_lexical_v0'

    def __init__(self, path, owner_id, *, counter, budget_tokens):
        self.store = MemoryStore(path, owner_id)
        self.counter, self.budget_tokens = counter, budget_tokens
        self.owner_id = owner_id
        self._appends = 0
        self._queries = 0

    def append(self, event):
        result = self.store.append(event)
        self._appends += 1
        return result

    def withdraw(self, event_id):
        return self.store.withdraw(event_id)

    def recall(self, question):
        if not isinstance(question, str) or not question.strip():
            raise ValueError('natural question required')
        started = time.monotonic()
        before = self.store.snapshot()
        # Index query does not load all historical text. Recent turns are a
        # declared fallback only when lexical retrieval finds nothing. No model
        # understanding or automatic object resolution is claimed.
        candidates = self.store.search(question, max_candidates=64, limit=16)
        fallback = not bool(candidates)
        if fallback:
            candidates = list(reversed(self.store.recent(limit=8)))
        packet = pack_evidence(candidates, self.counter, self.budget_tokens,
                               before, self.mode)
        packet['receipt'].update(query_sha256=digest(question),
            fallback='bounded_recent' if fallback else None,
            local_query_seconds=time.monotonic()-started,
            history_text_scanned_by_python=False,
            semantic_state_used=False, model_calls=0)
        if not self.validate(packet):
            raise RuntimeError('source snapshot changed during query; packet must be rebuilt')
        self._queries += 1
        return packet

    def validate(self, packet):
        try:
            if packet['provider_calls'] != 0 or packet['semantic_quality_verified'] is not False:
                return False
            if packet['budget_tokens'] != self.budget_tokens:
                return False
            if packet['receipt']['tokenizer'] != self.counter.identity:
                return False
            fixed = dict(mode=self.mode,
                         budget_kind='controlled_memory_evidence_window',
                         native_context_exceeded=False, original_events_clipped=False,
                         provider_wire_measured=False, semantic_state_used=False, model_calls=0)
            if any(packet['receipt'].get(key) != value for key, value in fixed.items()):
                return False
            envelope = evidence_envelope(packet['evidence'])
            if digest(envelope) != packet['receipt']['model_visible_envelope_sha256']:
                return False
            actual = self.counter.count(canonical(envelope))
            if actual != packet['used_tokens'] or actual > self.budget_tokens:
                return False
            refs = [dict(id=e['id'], source_sha256=e['source_sha256']) for e in packet['evidence']]
            if refs != packet['selected_sources'] or not self.store.validate(packet):
                return False
            # Revalidate text as well as IDs/hashes; edited carrier text must
            # never pass by retaining the old source hash next to it.
            return all(visible_event(self.store.read(e['id'])) == e for e in packet['evidence'])
        except (KeyError, TypeError, ValueError, LookupError):
            return False

    def stats(self):
        return dict(events=self.store.count(), snapshot=self.store.snapshot(),
                    process_appends=self._appends, process_queries=self._queries,
                    provider_calls=0, semantic_quality_verified=False)

    def close(self):
        self.store.close()
