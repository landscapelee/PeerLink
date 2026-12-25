"""Offline checks for opt-in desktop synchronization."""
import json
import os
import sqlite3
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import threading
import group_chat as g
import client_sync as s
import agy_hook as hook
import codex_hook
import codex_sync as cs
import discussion as d
import peerlink as pl

UID='01010101-0000-0000-0000-000000000000'
CHAT='a'*24
OTHER='b'*24

def turn(key='a',text='msg',reply='final'):
    return dict(id=key,status='completed',items=[
        dict(type='userMessage',content=[dict(type='text',text=text),dict(type='image',url='secret')]),
        dict(type='agentMessage',phase='commentary',text='hidden'),
        dict(type='commandExecution',text='command'),
        dict(type='agentMessage',phase='final_answer',text=reply)])

class Fake:
    def __init__(self,turns=()):
        self.turns=list(turns)
        self.calls=[]
    def read(self,uid):return self.turns
    def resume(self,uid):return self.turns
    def call(self,method,params):
        self.calls.append((method,params))
        if method=='thread/start':return dict(thread=dict(id=UID))
        if method=='turn/start':
            t=turn('generated',params['input'][0]['text'],'response')
            self.turns.append(t)
            return dict(turn=t)
        return {}
    def stream(self):
        yield dict(method='turn/completed',params=dict(threadId=UID,turn=self.turns[-1]))
    def close(self):pass

class TestLinks(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home=Path(folder.name)
        self.file=self.home/'peerlink.sqlite'
        self.db=db=sqlite3.connect(self.file)
        self.addCleanup(db.close)
        with pl.database(self.home) as c:pl.timeline(c)
        g.setup(db);d.setup(db)
        self.prev=self.post('first')
        self.post('unrelated',OTHER)
        self.log=self.home/'.gemini/antigravity/brain'/UID/'.system_generated/logs/transcript.jsonl'
        self.log.parent.mkdir(parents=True)
        self.event=dict(hookEventName='PreInvocation',conversationId=UID,rootConversationId=UID,invocationNum=0,
                        transcriptPath=str(self.log.parent/'transcript_full.jsonl'),lastUserInput='hello')
    def post(self,text,chat=CHAT):
        with self.db:return d.post(self.db,chat,'abc','me','both',text,0,1)
    def runhook(self,**kwargs):
        with patch.dict(os.environ,{'PEERLINK_CHILD':''}):
            return hook.handle(dict(self.event,**kwargs),self.file,self.home)
    def pair(self):
        code=s.ticket(self.db,CHAT)
        self.event['lastUserInput']=code+' test'
        return self.runhook()
    def record(self,n,body,**kwargs):
        entry=dict(type='PLANNER_RESPONSE',source='MODEL',status='DONE',content=body,step_index=n,**kwargs)
        with self.log.open('ab') as f:f.write((json.dumps(entry)+'\n').encode())
    def stop(self,reason='NO_TOOL_CALL'):
        return self.runhook(hookEventName='Stop',terminationReason=reason)
    def cod(self):
        with self.db:self.db.execute("INSERT INTO client_links VALUES(?,'codex',?,0,'ok',?)",(CHAT,UID,s.now()))
    def test_unrelated(self):
        before=self.db.total_changes
        self.assertEqual(self.runhook(),{})
        self.assertEqual(self.stop(),{})
        self.assertEqual(self.db.total_changes,before)
        self.assertFalse(self.db.execute('SELECT * FROM client_pending').fetchone())
    def test_child_and_bad_id_rejected(self):
        self.event['lastUserInput']=s.ticket(self.db,CHAT)
        self.assertFalse(self.runhook(rootConversationId='parent'))
        self.assertFalse(self.runhook(conversationId='../invalid'))
        with patch.dict(os.environ,{'PEERLINK_CHILD':'1'}):
            self.assertFalse(hook.handle(self.event,self.file,self.home))
    def test_expired_superseded(self):
        a=s.ticket(self.db,CHAT);b=s.ticket(self.db,CHAT)
        self.assertFalse(self.runhook(lastUserInput=a))
        with self.db:self.db.execute('UPDATE client_tickets SET expiry=0')
        self.assertFalse(self.runhook(lastUserInput=b))
    def test_pair_scope(self):
        ctx=str(self.pair())
        self.assertIn('first',ctx);self.assertNotIn('unrelated',ctx)
        self.assertNotIn(self.event['lastUserInput'].split()[1],ctx)
        self.assertFalse(self.db.execute('SELECT * FROM client_tickets').fetchone())
        self.assertFalse(self.runhook(invocationNum=1))
    def test_pair_cancel(self):
        self.record(1,'old')
        self.pair();self.stop('ERROR')
        self.assertFalse(self.db.execute('SELECT * FROM client_pending').fetchone())
        self.assertEqual(len(g.export(self.db)[CHAT]),1)
    def test_stop_once_two_turns(self):
        self.record(0,'old')
        self.pair()
        self.record(2,'first answer',thinking='private')
        self.stop();self.stop()
        self.post('next')
        nxt=str(self.runhook(lastUserInput='second'))
        self.assertIn('next',nxt)
        self.assertNotIn('first answer',nxt)
        self.record(5,'second answer')
        self.stop()
        data=g.export(self.db)
        flags=s.info(self.db,data)
        self.assertTrue(flags[CHAT]['agy']['ready'])
        self.assertEqual([p['question'] for p in reversed(data[CHAT])],['first','test','first answer','next','second','second answer'])
        self.assertNotIn('private',str(data));self.assertNotIn(UID,str(flags))
    def test_ag_disconnect_mid_turn(self):
        self.pair()
        with self.db:s.disconnect(self.db,CHAT,'agy')
        self.record(3,'other')
        self.stop()
        self.assertEqual(len(g.export(self.db)[CHAT]),1)
    def test_cod_no_loop(self):
        self.cod()
        fake=Fake([turn()])
        for _ in range(2):cs.sync(fake,self.db,CHAT,UID)
        self.assertEqual([x[0] for x in fake.calls],['thread/inject_items'])
        self.assertEqual(len(g.export(self.db)[CHAT]),3)
        self.assertNotIn('final',str(fake.calls));self.assertIn('first',str(fake.calls))
        data=s.digest(self.db,CHAT)[0]
        for word in ('secret','command','hidden','unrelated'):self.assertNotIn(word,data)
        self.assertIn('final',data)
        self.assertIn('msg',data)
    def test_busy(self):
        self.cod()
        fake=Fake([dict(turn(),status='inProgress')])
        cs.sync(fake,self.db,CHAT,UID)
        self.assertFalse(fake.calls)
        self.assertEqual(len(g.export(self.db)[CHAT]),1)
    def test_failed_transfer(self):
        self.cod()
        fake=Fake()
        with patch.object(fake,'call',side_effect=RuntimeError()),self.assertRaises(RuntimeError):
            cs.sync(fake,self.db,CHAT,UID)
        self.assertEqual(cs.link(self.db,CHAT)[1],0)
    def test_official_delegation(self):
        self.cod()
        t=turn()
        t['items'][0]=dict(type='functionCallOutput',namespace='codex_app',name='send_message_to_thread',output='private')
        cs.collect(self.db,CHAT,UID,[t])
        self.assertIn('final',str(g.export(self.db)))
        self.assertNotIn('private',str(g.export(self.db)))
    def test_group_owns_its_reply(self):
        cs.enable(self.db,CHAT)
        fake=Fake()
        job=d.Discussion(threading.RLock(),self.db,CHAT,'Ping','codex','codex',1,{'codex':dict(model='model',effort='low')})
        with patch.object(cs,'RPC',return_value=fake),patch.object(pl,'binary',return_value='fake'),patch.object(pl,'check_login'),patch.dict(os.environ,{'PEERLINK_CHILD':''}):
            job.run(self.home)
        self.assertEqual(g.export(self.db)[CHAT][0]['question'],'response')
        self.assertEqual(fake.calls[-1][1]['effort'],'low')
        cs.sync(fake,self.db,CHAT,UID)
        self.assertEqual(len(g.export(self.db)[CHAT]),3)
        self.assertEqual([x[0] for x in fake.calls],['thread/start','thread/name/set','turn/start'])
    def test_no_leak_on_unlink(self):
        self.cod()
        with self.db:s.disconnect(self.db,CHAT,'codex')
        cs.collect(self.db,CHAT,UID,[turn()])
        self.assertEqual(len(g.export(self.db)[CHAT]),1)
    def test_reader_can_still_receive_while_desktop_writes(self):
        self.cod()
        fake=Fake([turn()])
        with patch.object(fake,'resume',side_effect=cs.ActiveWriter):
            cs.sync(fake,self.db,CHAT,UID)
        self.assertFalse(fake.calls)
        self.assertEqual(cs.link(self.db,CHAT)[1],0)
        self.assertEqual(len(g.export(self.db)[CHAT]),3)
        cs.sync(fake,self.db,CHAT,UID)
        self.assertEqual(len(fake.calls),1)
    def test_desktop_fallback_one_reply(self):
        self.cod()
        job=d.Discussion(threading.RLock(),self.db,CHAT,'Hi','codex','codex',1,{})
        with patch.object(cs,'respond',side_effect=cs.ActiveWriter),patch.object(pl,'_ask_once',return_value=dict(text='ordinary',conversation='token')) as run:
            job.run(self.home)
            run.assert_called_once()
        self.assertEqual(g.export(self.db)[CHAT][0]['question'],'ordinary')
        self.assertEqual(cs.link(self.db,CHAT)[1],0)
    def test_codex_hook_scope_delta(self):
        self.cod()
        e=dict(hook_event_name='UserPromptSubmit',session_id=UID,prompt='private')
        with patch.dict(os.environ,{'PEERLINK_CHILD':''}):
            self.assertFalse(codex_hook.handle(dict(e,session_id=UID[:-1]+'2'),self.file))
            self.assertFalse(codex_hook.handle(dict(e,hook_event_name='Stop'),self.file))
            msg=codex_hook.handle(e,self.file)['hookSpecificOutput']['additionalContext']
            self.assertIn('first',msg);self.assertNotIn('unrelated',msg)
            self.assertNotIn('private',msg)
            self.assertFalse(codex_hook.handle(e,self.file))
            with self.db:s.disconnect(self.db,CHAT,'codex')
            self.post('another')
            self.assertFalse(codex_hook.handle(e,self.file))
    def test_codex_no_reentry(self):
        self.cod()
        with patch.dict(os.environ,{'PEERLINK_CHILD':'1'}):
            self.assertFalse(codex_hook.handle(dict(hook_event_name='UserPromptSubmit',session_id=UID),self.file))
    def test_bounded(self):
        self.post('z'*40000)
        msg,_=s.digest(self.db,CHAT)
        self.assertLess(len(msg),15200)
        self.assertIn('节选',msg)

if __name__=='__main__':unittest.main()
