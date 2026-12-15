"""One pack-priority increment: stable defer of exact already-visible originals.

The frozen parent discovers the pool once. This module adds no source search,
model, embedding, text rewriting, reader contract or budget. Full originals are
still rendered by ordinary R1 source_use, never by the old text_ref renderer.
"""
import copy
import hashlib
import json
from datetime import datetime
from .query_gap import QueryGapEngine
from .engine import RemEngine, canonical, digest, evidence_envelope, pack_evidence, visible_event

MODE = 'rem_r1_exact_base_prepack_v1'
BUDGET = 8192


def need(ok, why):
    if not ok:
        raise ValueError(why)


class _RecordStore:
    """Local compositional recorder, not a global patched method or new query."""
    def __init__(self, store):
        self.store, self.searches, self.recents, self.contexts = store, [], [], []

    def __getattr__(self, key):
        return getattr(self.store, key)

    def search(self, *args, **kwargs):
        rows = self.store.search(*args, **kwargs)
        self.searches.append((args, kwargs, copy.deepcopy(rows)))
        return rows

    def recent(self, *args, **kwargs):
        rows = self.store.recent(*args, **kwargs)
        self.recents.append((args, kwargs, copy.deepcopy(rows)))
        return rows

    def context(self, *args, **kwargs):
        rows = self.store.context(*args, **kwargs)
        self.contexts.append((args, kwargs, copy.deepcopy(rows)))
        return rows


def capture_parent(store, counter, question, *, query_clock, budget_tokens=BUDGET):
    """Call unchanged QueryGap exactly once; retain its ORIGINAL ranked pool."""
    need(budget_tokens == BUDGET, 'prepack_same_frozen_8192_budget_required')
    recorder = _RecordStore(store)
    engine = QueryGapEngine.__new__(QueryGapEngine)
    engine.store, engine.counter, engine.budget_tokens = recorder, counter, budget_tokens
    engine.owner_id, engine._queries, engine._appends = store.owner_id, 0, 0
    packet = engine.recall(question)
    need(len(recorder.searches) == 1 and recorder.searches[0][0] == (question,) and
         recorder.searches[0][1] == dict(max_candidates=64, limit=16), 'parent_search_shape_changed')
    fallback = packet['receipt']['fallback']
    need(fallback in (None, 'bounded_recent'), 'parent_fallback_changed')
    if fallback:
        need(len(recorder.recents) == 1 and recorder.recents[0][1] == dict(limit=8) and
             not recorder.searches[0][2] and not recorder.contexts, 'parent_fallback_probe_changed')
        first = list(reversed(recorder.recents[0][2]))
    else:
        need(not recorder.recents, 'unexpected_parent_recent_lookup')
        first = recorder.searches[0][2]
    gaps = packet['receipt']['mechanism']['gaps']
    need(len(recorder.contexts) == len(gaps) <= 4, 'parent_gap_probe_shape_changed')
    ranked, seen, probes = [], set(), []
    initial_ids = [row['id'] for row in first]
    for row in first:
        if row['id'] not in seen:
            ranked.append(visible_event(row)); seen.add(row['id'])
    for (args, kwargs, rows), gap in zip(recorder.contexts, gaps):
        need(args == (gap['anchor_id'],) and kwargs == dict(radius=2), 'parent_context_order_changed')
        source = gap['source_id']
        if source is not None:
            matches = [r for r in rows if r['id'] == source]
            need(len(matches) == 1 and matches[0]['role'] == 'assistant', 'parent_gap_target_changed')
            if source not in seen:
                ranked.append(visible_event(matches[0])); seen.add(source)
        probes.append(dict(anchor_id=gap['anchor_id'], source_id=source,
                           context_source_ids=[r['id'] for r in rows]))
    clock = datetime.fromisoformat(query_clock.replace('Z', '+00:00'))
    for event in ranked:
        need(event['owner_id'] == store.owner_id and
             datetime.fromisoformat(event['occurred_at'].replace('Z', '+00:00')) <= clock,
             'foreign_or_future_parent_candidate')
        need(visible_event(store.read(event['id'])) == event, 'parent_candidate_revision_changed')
    need(store.snapshot() == packet['snapshot'], 'parent_source_snapshot_changed')
    packet = copy.deepcopy(packet)
    packet['receipt'].pop('local_query_seconds', None)  # nondeterministic local timing is not a source identity
    return dict(format='rem-r1-frozen-parent-pool-v1', question=question, query_clock=query_clock,
                snapshot=copy.deepcopy(packet['snapshot']), parent_packet=packet, candidates=ranked,
                candidate_pool_sha256=digest(ranked),
                trace=dict(search_calls=1, search_max_candidates=64, search_return_limit=16,
                           fallback=fallback, initial_ranked_candidate_ids=initial_ids,
                           actual_parent_gap_target_ids=[g['source_id'] for g in gaps if g['source_id'] is not None],
                           unique_gap_added_ids=[e['id'] for e in ranked if e['id'] not in set(initial_ids)],
                           gap_context_calls=len(probes), gap_probes=probes,
                           candidate_depth_not_expanded=True, additional_searches=0,
                           model_calls=0, embedding_calls=0))


def _prefix(message):
    if message.get('role') != 'user':
        return None
    try:
        value = json.loads(message['content'])
    except (ValueError, TypeError):
        return None
    return value if isinstance(value, dict) and set(value) == {'context_type', 'conversation_summary'} and value['context_type'] == 'conversation_prefix' else None


def visible_bindings(product):
    """Ambiguous, partial, unbound or absent originals are NOT covered."""
    if not product or not product.get('base_messages'):
        return {}
    messages, prepared = product['base_messages'], product['prepared']
    need(hashlib.sha256(json.dumps(messages,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest() == product['base_messages_sha256'], 'actual_product_base_changed')
    candidates = {}
    def add(eid, hit):
        candidates.setdefault(eid, []).append(hit)
    for i, message in enumerate(messages):
        prefix = _prefix(message)
        if prefix is None:
            continue
        summary = prefix['conversation_summary']
        need(summary == prepared['summary'], 'summary_not_actual_final_base')
        for j, entry in enumerate(summary['entries']):
            role = {'user_statement': 'user', 'assistant_proposal': 'assistant'}.get(entry.get('kind'))
            if role and entry.get('complete') is True:
                add(entry['event_id'], dict(role=role, text=entry['text'], message=i,
                    path=['conversation_summary', 'entries', j, 'text'], kind='complete_summary_entry'))
    available = [(i, m) for i, m in enumerate(messages[1:-1], 1) if _prefix(m) is None]
    for event in prepared['history']:
        role = {'user_message': 'user', 'assistant_message': 'assistant'}.get(event['event_type'])
        text = event['payload'].get('content')
        matches = [(i, m) for i, m in available if m['role'] == role and m['content'] == text]
        if role and isinstance(text, str) and len(matches) == 1:
            add(event['id'], dict(role=role, text=text, message=matches[0][0], path=[], kind='unique_recent_fulltext'))
    current = json.loads(messages[-1]['content'])
    if isinstance(current.get('current_message'), str):
        add(product['current_product_user_event_id'], dict(role='user', text=current['current_message'],
            message=len(messages)-1, path=['current_message'], kind='exact_current_message'))
    return {eid: rows[0] for eid, rows in candidates.items() if len(rows) == 1}


def make_packet(carrier, store, counter, product, *, budget_tokens=BUDGET):
    need(budget_tokens == BUDGET and carrier['format'] == 'rem-r1-frozen-parent-pool-v1',
         'frozen_parent_pool_and_8192_required')
    need(carrier['snapshot'] == store.snapshot() == carrier['parent_packet']['snapshot'],
         'source_revision_or_owner_changed')
    pool = carrier['candidates']
    need(digest(pool) == carrier['candidate_pool_sha256'] and
         len({e['id'] for e in pool}) == len(pool), 'candidate_pool_changed')
    for event in pool:
        need(event['owner_id'] == store.owner_id and visible_event(store.read(event['id'])) == event,
             'candidate_owner_role_text_or_revision_changed')
    visible = visible_bindings(product)
    mapping = product.get('original_to_product_event_ids', {}) if product else {}
    if product:
        need(product['checkpoint']['query_event']['owner_id'] == store.owner_id and
             isinstance(mapping, dict), 'product_owner_or_mapping_changed')
    covered, proof = set(), []
    for event in pool:
        hit = visible.get(mapping.get(event['id']))
        if hit is None or hit['role'] != event['role'] or hit['text'] != event['text']:
            continue
        covered.add(event['id'])
        proof.append(dict(source_id=event['id'], source_sha256=event['source_sha256'],
                          owner_id=store.owner_id, source_revision=carrier['snapshot']['revision'],
                          product_event_id=mapping[event['id']], role=event['role'],
                          text_utf8_sha256=hashlib.sha256(event['text'].encode()).hexdigest(), base_location=hit))
    ordered = [e for e in pool if e['id'] not in covered] + [e for e in pool if e['id'] in covered]
    if covered:
        result = pack_evidence(ordered, counter, budget_tokens, carrier['snapshot'], MODE)
        result['receipt'].update(query_sha256=digest(carrier['question']), fallback=carrier['trace']['fallback'],
                                 semantic_state_used=False, model_calls=0)
    else:
        # Exact parent selection, including its original additive gap behavior.
        result = copy.deepcopy(carrier['parent_packet']); result['receipt']['mode'] = MODE
    result['receipt']['prepack'] = dict(candidate_pool_sha256=carrier['candidate_pool_sha256'],
        original_candidate_ids=[e['id'] for e in pool], packed_priority_ids=[e['id'] for e in ordered],
        covered_source_ids=[e['id'] for e in pool if e['id'] in covered], coverage_proofs=proof,
        uncovered_relative_rank_preserved=True, covered_relative_rank_preserved=True,
        parent_selected_source_ids=[e['id'] for e in carrier['parent_packet']['evidence']],
        no_coverage_uses_exact_parent_selection=not bool(covered),
        base_messages_sha256=product['base_messages_sha256'] if product else None,
        source_bindings_sha256=digest(mapping),
        product_source_binding_sha256=digest(product['source_binding']) if product else None,
        source_snapshot=carrier['snapshot'], no_text_rewriting=True, no_extra_search=True,
        reader_profile='source_use', additional_model_calls=0, additional_embedding_calls=0)
    checker = RemEngine.__new__(RemEngine)
    checker.mode, checker.store, checker.counter, checker.budget_tokens = MODE, store, counter, budget_tokens
    need(RemEngine.validate(checker, result), 'complete_prepack_packet_source_validation_failed')
    return result


def verify_packet(packet, carrier, store, counter, product):
    fresh = capture_parent(store, counter, carrier['question'], query_clock=carrier['query_clock'])
    need(fresh == carrier, 'frozen_original_parent_pool_rebuild_changed')
    need(make_packet(fresh, store, counter, product) == packet, 'exact_prepack_priority_rebuild_changed')
    return True
