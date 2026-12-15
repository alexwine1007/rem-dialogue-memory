"""Offline research adapter over the immutable R1-P RC1 source tree."""
from collections import Counter
from copy import deepcopy
from datetime import datetime
from hashlib import sha256
from threading import local

from rem_r1p import RemMemory
from rem_r1p.core.engine import canonical,digest,evidence_envelope,visible_event
from rem_r1p.core.r1_prepack import capture_parent,make_packet,visible_bindings,need,BUDGET

ROLES={'user','assistant'}
class _Counts:
    """Private, bounded to the current request. No source strings or cross-request lookup."""
    def __init__(self,delegate):
        self.delegate=delegate
        self.identity=delegate.identity
        self.counts={}
    def count(self,text):
        key=sha256(text.encode()).digest()
        if key not in self.counts:
            self.counts[key]=self.delegate.count(text)
        return self.counts[key]

def binding_filter(product):
    """Defer a source only if its visible location uniquely identifies it both ways."""
    if not product:return product
    view=deepcopy(product)
    bindings=visible_bindings(view)
    mapping=view.get('original_to_product_event_ids',{})
    locations=Counter((v['message'],tuple(v['path'])) for v in bindings.values())
    targets=Counter(mapping.values())
    # An identical recent string may identify an ambiguous second event even
    # if that event also has a distinct summary location.
    counts=Counter((e['event_type'],e['payload'].get('content')) for e in view['prepared']['history']
                   if isinstance(e['payload'].get('content'),str))
    clean={}
    for src,dst in mapping.items():
        hit=bindings.get(dst)
        if not hit or targets[dst]!=1 or locations[hit['message'],tuple(hit['path'])]!=1:continue
        if hit['kind']=='unique_recent_fulltext' and counts[hit['role']+'_message',hit['text']]!=1:continue
        clean[src]=dst
    view['original_to_product_event_ids']=clean
    return view

def _time(value):
    t=datetime.fromisoformat(value.replace('Z','+00:00'))
    need(t.tzinfo is not None,'timezone_required')
    return t

class ReviewMemory(RemMemory):
    """New chat-only projection. Recompute sources on every validation, including cache hits."""
    def __init__(self,*args,policy='pair',**kwargs):
        need(policy in ('reuse','rank','pair'),'unknown_policy')
        super().__init__(*args,**kwargs)
        self.policy=policy
        self._active=local()

    def append(self,event):
        need(event.get('role') in ROLES,'only_authorized_conversation_events')
        _time(event['occurred_at'])
        return super().append(event)

    def _extensions(self,carrier,selected,covered):
        if self.policy=='reuse' or carrier['trace']['fallback']:return
        excluded=covered|set(selected)
        if self.policy=='rank':
            # Same four-user limit, but spend unused capacity in further lexical rank order.
            for row in self.store.search(carrier['question'],max_candidates=64,limit=64):
                if row['role']=='user' and row['id'] not in excluded:yield None,visible_event(row)
        else:
            for eid in carrier['trace']['initial_ranked_candidate_ids']:
                anchor=selected.get(eid)
                if not anchor or anchor['role']!='assistant':continue
                for row in self.store.context(eid,radius=1):
                    if (row['sequence']==anchor['sequence']-1 and row['session_id']==anchor['session_id']
                        and row['role']=='user' and row['id'] not in excluded
                        and _time(row['occurred_at'])<=_time(anchor['occurred_at'])):
                        yield eid,visible_event(row)

    def _build(self,question,clock,product,counter):
        cutoff=_time(clock)
        carrier=capture_parent(self.store,counter,question,query_clock=clock)
        need(all(ev['role'] in ROLES for ev in carrier['candidates']),'unexpected_role_in_source_store')
        safe=binding_filter(product)
        packet=make_packet(carrier,self.store,counter,safe)
        selected={e['id']:e for e in packet['evidence']}
        original=set(selected)
        covered=set(packet['receipt']['prepack']['covered_source_ids'])
        # A complementary event can be absent from the original candidate pool.
        visible=visible_bindings(safe)
        mapping=safe.get('original_to_product_event_ids',{}) if safe else {}
        probes=[]
        for anchor,ev in self._extensions(carrier,selected,covered):
            need(ev['owner_id']==self.store.owner_id and _time(ev['occurred_at'])<=cutoff,'invalid_extension_scope')
            hit=visible.get(mapping.get(ev['id']))
            if hit and (hit['role'],hit['text'])==(ev['role'],ev['text']):continue
            proposed=sorted([*selected.values(),ev],key=lambda e:e['sequence'])
            tokens=counter.count(canonical(evidence_envelope(proposed)))
            probes.append(dict(anchor=anchor,source=ev['id'],included=tokens<=BUDGET))
            if tokens<=BUDGET:selected[ev['id']]=ev
            if len(probes)==4:break
        if self.policy!='reuse':
            events=sorted(selected.values(),key=lambda ev:ev['sequence'])
            packet['evidence']=events
            packet['selected_sources']=[dict(id=e['id'],source_sha256=e['source_sha256']) for e in events]
            receipt=packet['receipt']
            receipt['model_visible_envelope_sha256']=digest(evidence_envelope(events))
            receipt['omitted_candidate_ids']=sorted((set(receipt['omitted_candidate_ids'])|{p['source'] for p in probes})-set(selected))
            receipt['candidate_count']=len(events)+len(receipt['omitted_candidate_ids'])
            receipt['extension']=dict(strategy=self.policy,probes=probes,parent_kept=original<=set(selected))
            receipt['mode']='review-'+self.policy
        text=canonical(evidence_envelope(packet['evidence']))
        packet['used_tokens']=counter.count(text)
        need(packet['used_tokens']<=BUDGET and original<=set(selected),'budget_or_parent_loss')
        need(all(visible_event(self.store.read(e['id']))==e for e in selected.values())
             and self.store.validate(packet),'stale_or_tampered_source')
        return dict(packet=packet,carrier=carrier,product=deepcopy(product),augmentation_text=text)

    def recall(self,question,*,query_clock,product=None):
        self._active.state=None
        counter=_Counts(self.counter)
        result=self._build(question,query_clock,product,counter)
        self._active.state=(id(result),counter,digest(result))
        return result

    def validate(self,recalled):
        active=getattr(self._active,'state',None)
        self._active.state=None
        counter=_Counts(self.counter)
        if active and active[0]==id(recalled):
            need(active[2]==digest(recalled),'result_changed')
            counter=active[1]
        carrier=recalled['carrier']
        fresh=self._build(carrier['question'],carrier['query_clock'],recalled['product'],counter)
        need(fresh==recalled and self.store.validate(fresh['packet']),'fresh_source_mismatch')
        return True

    def close(self):
        self._active.state=None
        super().close()
