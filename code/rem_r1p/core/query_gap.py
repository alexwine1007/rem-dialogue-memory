"""Additive, bounded back-reference probes after ordinary query retrieval.

The original Rem packet is kept in full. A lexical deictic marker is only a
reason to inspect nearby prior context, never proof of adoption or a resolved
referent. No model, embedding, semantic state, recursive search or recent quota.
"""
import re
import time

from .engine import RemEngine, canonical, digest, evidence_envelope, visible_event


MAX_GAPS = 4
CHINESE_BACKREF = ('你这', '你那', '这个', '那个', '这种', '那种', '这份', '那份',
                   '这套', '那套', '上述', '前述', '刚才')
ENGLISH_BACKREF = re.compile(r'\b(?:this|that|above|previous)\b', re.IGNORECASE)


def reference_marker(text):
    for marker in CHINESE_BACKREF:
        if marker in text:
            return marker
    found = ENGLISH_BACKREF.search(text)
    return found.group().lower() if found else None


class QueryGapEngine(RemEngine):
    """Preserve lexical baseline; spend only remaining budget on <=4 probes."""
    mode = 'rem_query_gap_v1'

    def recall(self, question):
        started = time.monotonic()
        packet = super().recall(question)
        baseline = list(packet['evidence'])
        baseline_ids = [event['id'] for event in baseline]
        baseline_tokens = packet['used_tokens']
        selected = list(baseline)
        selected_ids = set(baseline_ids)
        known_ids = selected_ids | set(packet['receipt']['omitted_candidate_ids'])
        extra_ids, gaps = set(), []
        # A no-hit recent fallback is not query-conditioned evidence and cannot
        # authorize this additional search. No gap probe is run for that case.
        if packet['receipt']['fallback'] is None:
            for anchor in reversed(baseline):
                if anchor['role'] != 'user':
                    continue
                marker = reference_marker(anchor['text'])
                if marker is None:
                    continue
                if len(gaps) == MAX_GAPS:
                    break
                row = dict(anchor_id=anchor['id'], kind='explicit_backward_reference_marker',
                           marker=marker, semantic_resolution_verified=False,
                           source_id=None, status='not-found')
                gaps.append(row)
                context = self.store.context(anchor['id'], radius=2)
                if any(event['owner_id'] != self.owner_id or event['session_id'] != anchor['session_id']
                       for event in context):
                    raise ValueError('foreign owner/session returned by context lookup')
                preceding = [event for event in context if event['role'] == 'assistant'
                             and event['sequence'] < anchor['sequence']]
                if not preceding:
                    continue
                candidate = visible_event(max(preceding, key=lambda event: event['sequence']))
                row['source_id'] = candidate['id']
                if candidate['id'] not in known_ids:
                    extra_ids.add(candidate['id'])
                if candidate['id'] in selected_ids:
                    row.update(status='found', already_in_baseline_or_added=True)
                    continue
                proposal = sorted(selected + [candidate], key=lambda event: event['sequence'])
                cost = self.counter.count(canonical(evidence_envelope(proposal)))
                if cost <= self.budget_tokens:
                    selected = proposal; selected_ids.add(candidate['id'])
                    row.update(status='found', already_in_baseline_or_added=False)
                else:
                    row['status'] = 'budget-excluded'
                    if candidate['id'] not in packet['receipt']['omitted_candidate_ids']:
                        packet['receipt']['omitted_candidate_ids'].append(candidate['id'])
        if not set(baseline_ids) <= selected_ids:
            raise AssertionError('gap probes must preserve every baseline source')
        envelope = evidence_envelope(selected)
        packet['evidence'] = selected
        packet['selected_sources'] = [dict(id=event['id'], source_sha256=event['source_sha256']) for event in selected]
        packet['used_tokens'] = self.counter.count(canonical(envelope))
        receipt = packet['receipt']
        receipt['candidate_count'] += len(extra_ids)
        receipt['omitted_candidate_ids'] = [source for source in receipt['omitted_candidate_ids'] if source not in selected_ids]
        receipt.update(model_visible_envelope_sha256=digest(envelope),
            local_query_seconds=time.monotonic() - started, embedding_calls=0,
            mechanism=dict(version='query-baseline-additive-backref-v1',
                baseline_selected_source_ids=baseline_ids, baseline_used_tokens=baseline_tokens,
                baseline_sources_preserved=True, baseline_repacking=False,
                gap_limit=MAX_GAPS, gap_order='selected_user_sources_newest_first', gaps=gaps,
                lookup_radius=2, lookup_sequence_scope='owner', same_session_only=True,
                probe_target='closest_preceding_assistant_in_bounded_slice',
                original_context_read_bound=36, context_point_lookup_bound=24,
                no_hit_fallback_probed=False, recursive_probes=False,
                semantic_interpretation=False, semantic_gap_resolution_verified=False))
        if not self.validate(packet):
            raise RuntimeError('source snapshot changed during query; packet must be rebuilt')
        return packet
