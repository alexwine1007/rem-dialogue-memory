"""Offline safety and source regression tests for the isolated chat adapter."""
import copy,hashlib,json,tempfile,unittest,sys
from pathlib import Path
from rem_candidate import binding_filter, ReviewMemory as ExperimentalMemory
from rem_chat import RemMemory as ReviewMemory
from rem_r1p import RemMemory
T='2026-12-01T00:00:00+00:00'
def ev(i,role,text,session='s',t=T):return dict(id=i,role=role,owner_id='me',text=text,session_id=session,occurred_at=t)
def recall(m,question='咖啡口味'):
    result=m.recall(question,query_clock=T)
    m.validate(result)
    return [r['id'] for r in result['packet']['evidence']]
def prod(rows,mapping):
    msgs=[dict(role='system',content='…'),dict(role='user',content='周四'),dict(role='user',content=json.dumps(dict(current_message='下一步呢')))]
    return dict(base_messages=msgs,prepared=dict(history=[dict(id=i,event_type='user_message',payload=dict(content='周四')) for i in rows]),
                base_messages_sha256=hashlib.sha256(json.dumps(msgs,ensure_ascii=False,separators=(',',':')).encode()).hexdigest(),
                original_to_product_event_ids=mapping,checkpoint=dict(query_event=dict(owner_id='me')),source_binding={},current_product_user_event_id='q')
class Checks(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'check.sqlite'
        self.m=ReviewMemory(self.path,'me')
        self.addCleanup(self.m.close)
    def seed(self):
        self.m.append(ev('u','user','我喝燕麦拿铁，冰块减半'))
        self.m.append(ev('a','assistant','记下咖啡口味了'))
    def test_source_reopen(self):
        self.seed()
        with RemMemory(self.path,'me') as frozen:
            # This fixture is a known lexical miss in RC1. Fast mode must
            # reproduce the original evidence, not claim to add the user turn.
            baseline=recall(frozen)
        self.assertEqual(recall(self.m),baseline)
        self.m.close()
        with ReviewMemory(self.path,'me') as m:self.assertEqual(recall(m),baseline)
        with ExperimentalMemory(self.path,'me',policy='pair') as m:
            self.assertEqual(recall(m),['u','a'])
            m.withdraw('u')
            self.assertEqual(recall(m),['a'])
        with ReviewMemory(self.path,'other') as m:self.assertFalse(recall(m))
    def test_chinese_update_and_restart(self):
        self.m.append(ev('offer','assistant','外拍先约周六，水边找角度。'))
        self.m.append(ev('old','user','外拍先按周六，胶卷带两卷。'))
        self.m.append(ev('new','user','外拍改在周一，耗材照旧。'))
        self.m.append(ev('state','user','外拍等回电，场地还没确认。'))
        packet=self.m.recall('外拍下一步',query_clock=T)
        self.assertTrue(self.m.validate(packet))
        self.assertEqual({e['id'] for e in packet['packet']['evidence']},{'offer','old','new','state'})
        self.m.close()
        with ReviewMemory(self.path,'me') as m:
            self.assertTrue(m.validate(packet))
            m.withdraw('old')
            with self.assertRaises(ValueError):m.validate(packet)
            self.assertEqual(set(recall(m,'外拍下一步')),{'offer','new','state'})
    def test_withdrawal(self):
        self.seed()
        result=self.m.recall('咖啡口味',query_clock=T)
        self.m.withdraw('u')
        with self.assertRaises(ValueError):self.m.validate(result)
        self.assertEqual(recall(self.m),['a'])
    def test_cross_session(self):
        self.m.append(ev('u','user','只允许内部讨论','a'))
        self.m.append(ev('a','assistant','咖啡口味','b'))
        self.assertEqual(recall(self.m),['a'])
    def test_withdrawn_between(self):
        self.m.append(ev('z','user','不是上一轮的问题'))
        self.seed()
        self.m.withdraw('u')
        self.assertEqual(recall(self.m),['a'])
    def test_changed(self):
        self.seed()
        result=self.m.recall('咖啡口味',query_clock=T)
        changed=copy.deepcopy(result)
        changed['packet']['evidence'][0]['text']='changed'
        with self.assertRaises(ValueError):self.m.validate(changed)
        result['augmentation_text']+='!'
        with self.assertRaises(ValueError):self.m.validate(result)
    def test_future(self):
        self.seed()
        with self.assertRaises(ValueError):self.m.recall('咖啡口味',query_clock='2020-12-01T00:00:00+00:00')
    def test_disallow_internal(self):
        for role in ['system','developer','tool']:
            with self.assertRaises(ValueError):self.m.append(ev(role,role,'synthetic'))
        with RemMemory(self.path,'me') as old:old.append(ev('t','tool','internal'))
        for q in ['internal','南极']:
            with self.assertRaises(ValueError):recall(self.m,q)
    def test_unique_visible(self):
        for ids,bindings,expected in [(['A','B'],{'1':'A','2':'B'},{}),(['A'],{'1':'A','2':'A'},{}),(['A'],{'1':'A'},{'1':'A'})]:
            original=prod(ids,bindings)
            self.assertEqual(binding_filter(original)['original_to_product_event_ids'],expected)
            self.assertEqual(original['original_to_product_event_ids'],bindings)
    def test_bound_source(self):
        self.m.append(ev('1','user','周四'))
        self.m.append(ev('2','user','周四'))
        result=self.m.recall('周四',query_clock=T,product=prod(['A','B'],{'1':'A','2':'B'}))
        self.assertFalse(result['packet']['receipt']['prepack']['covered_source_ids'])
        self.assertTrue(self.m.validate(result))
    def test_no_fallback_expansion(self):
        self.seed()
        p=self.m.recall('南极',query_clock=T)
        self.assertEqual(p['packet']['receipt']['fallback'],'bounded_recent')
        self.assertNotIn('extension',p['packet']['receipt'])
    def test_budget(self):
        self.m.append(ev('u','user','原始记录 '*12000))
        self.m.append(ev('a','assistant','咖啡口味'))
        self.assertEqual(recall(self.m),['a'])
if __name__=='__main__':unittest.main()
