"""Offline regressions for group context, pause, transport, model defaults and math."""
import os, sqlite3, threading, tempfile, unittest, time, json, shutil, subprocess
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
import discussion as d, group_chat as g, peerlink as pl, client_sync as links
import codex_hook, codex_sync as cs, model_menu as menu, materials as mat
from test_client_sync import Fake, UID

class Review(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.file=self.root/'peerlink.sqlite'
        with pl.database(self.root) as db:
            pl.timeline(db);g.setup(db);d.setup(db)
        self.db=sqlite3.connect(self.file)
        self.addCleanup(self.db.close)
        self.chat=uuid4().hex[:24]
        self.lock=threading.RLock()
        for p in (patch.object(d,'GAP',0),patch.dict(os.environ,{'PEERLINK_CHILD':''}),
                  patch.object(pl,'binary',return_value='fake'),patch.object(pl,'check_login')):
            p.start();self.addCleanup(p.stop)

    def job(self,mode='standard',rounds=1,first='codex',who='both'):
        return d.Discussion(self.lock,self.db,self.chat,'question',who,first,rounds,{},mode=mode)

    def bind(self,side):
        with self.db:
            self.db.execute("INSERT INTO client_links VALUES(?,?,?,0,'ok',?)",(self.chat,side,UID,links.now()))

    def hook(self):
        return str(codex_hook.handle(dict(hook_event_name='UserPromptSubmit',session_id=UID,prompt='next'),self.file))

    def test_same_speaker_in_another_agy_session(self):
        self.bind('agy')
        with patch.object(pl,'run_cli',side_effect=lambda side,*a:(str(uuid4()),'group_'+side)):
            self.job().run(self.root)
        with self.db:links.add(self.db,self.chat,'agy','native_question','native_reply')
        event=dict(conversationId=UID,hookEventName='PreInvocation',lastUserInput='next')
        ctx=str(links.agy_event(self.db,event,self.root/'absent.log'))
        self.assertIn('group_agy',ctx)
        self.assertIn('group_codex',ctx)
        self.assertNotIn('native_reply',ctx)
        self.assertNotIn('group_agy',str(links.agy_event(self.db,event,self.root/'absent.log')))

    def test_fallback_is_delivered_exactly_once(self):
        self.bind('codex')
        with patch.object(cs,'respond',side_effect=cs.ActiveWriter),patch.object(pl,'run_cli',return_value=(str(uuid4()),'cli_reply')):
            self.job(who='codex').run(self.root)
        self.assertIn('cli_reply',self.hook())
        self.assertNotIn('cli_reply',self.hook())

    def test_fallback_reaches_subsequent_direct_turn(self):
        self.bind('codex')
        with patch.object(cs,'respond',side_effect=cs.ActiveWriter),patch.object(pl,'run_cli',return_value=(str(uuid4()),'cli_reply')):
            self.job(who='codex').run(self.root)
        rpc=Fake()
        with patch.object(cs,'RPC',return_value=rpc):
            self.job(who='codex').run(self.root)
        self.assertIn('cli_reply',rpc.calls[-1][1]['input'][0]['text'])
        self.assertFalse(links.digest(self.db,self.chat,cs.link(self.db,self.chat)[1],exclude='codex')[0])

    def test_direct_blind_second_not_duplicated(self):
        self.bind('codex')
        rpc=Fake()
        with patch.object(cs,'RPC',return_value=rpc),patch.object(pl,'run_cli',return_value=(str(uuid4()),'peer_answer')):
            self.job('blind',first='agy').run(self.root)
        ctx=self.hook()
        self.assertIn('peer_answer',ctx)
        self.assertNotIn('response',ctx)
        self.assertNotIn('peer_answer',self.hook())

    def test_blind_retry_after_sync_uses_clean_session_and_delivers_late_answer(self):
        for first in ['codex','agy']:
            with self.subTest(first=first):
                self.chat=uuid4().hex[:24]
                self.bind('codex')
                with patch.object(cs,'respond',side_effect=pl.Problem('timeout')),patch.object(pl,'run_cli',return_value=(str(uuid4()),'peer_secret')):
                    self.job('blind',2,first).run(self.root)
                pid=self.db.execute("SELECT id FROM room_posts WHERE chat=? AND state='error'",(self.chat,)).fetchone()[0]
                rpc=Fake()
                cs.sync(rpc,self.db,self.chat,UID)
                self.assertIn('peer_secret',str(rpc.calls))
                info=d.prepare_retry(self.db,self.chat,pid,{})
                with patch.object(cs,'respond',side_effect=AssertionError('contaminated thread')) as desktop,patch.object(pl,'run_cli',return_value=(str(uuid4()),'fresh_retry')) as cli:
                    d.run_retry(self.root,info)
                with self.db:
                    ctx=self.hook()
                    second=self.hook()
                    links.disconnect(self.db,self.chat,'codex')
                desktop.assert_not_called()
                cli.assert_called_once()
                self.assertIsNone(cli.call_args.args[2])
                self.assertNotIn('peer_secret',cli.call_args.args[1])
                self.assertIn('question',cli.call_args.args[1])
                self.assertIn('fresh_retry',ctx)
                self.assertNotIn('peer_secret',ctx)
                self.assertNotIn('fresh_retry',second)

    def test_direct_turn_after_second_blind_retry_receives_its_cli_result(self):
        self.bind('codex')
        with patch.object(cs,'respond',side_effect=pl.Problem('timeout')),patch.object(pl,'run_cli',return_value=(str(uuid4()),'peer_done')):
            self.job('blind',first='agy').run(self.root)
        pid=self.db.execute("SELECT id FROM room_posts WHERE chat=? AND state='error'",(self.chat,)).fetchone()[0]
        cs.sync(Fake(),self.db,self.chat,UID)
        info=d.prepare_retry(self.db,self.chat,pid,{})
        with patch.object(pl,'run_cli',return_value=(str(uuid4()),'isolated_retry_result')):
            d.run_retry(self.root,info)
        rpc=Fake()
        with patch.object(cs,'RPC',return_value=rpc):
            self.job(who='codex').run(self.root)
        self.assertIn('isolated_retry_result',rpc.calls[-1][1]['input'][0]['text'])
        self.assertNotIn('peer_done',rpc.calls[-1][1]['input'][0]['text'])

    def test_rebinding_does_not_inherit_old_receipts(self):
        self.bind('codex')
        with patch.object(pl,'run_cli',return_value=(str(uuid4()),'remote')):
            self.job(who='agy').run(self.root)
        self.assertIn('remote',self.hook())
        self.assertNotIn('remote',self.hook())
        with self.db:links.disconnect(self.db,self.chat,'codex')
        self.bind('codex')
        self.assertIn('remote',self.hook())

    def test_failed_sync_does_not_acknowledge(self):
        self.bind('codex')
        with patch.object(pl,'run_cli',return_value=(str(uuid4()),'remote')):
            self.job(who='agy').run(self.root)
        rpc=Fake()
        with patch.object(rpc,'call',side_effect=RuntimeError()),self.assertRaises(RuntimeError):
            cs.sync(rpc,self.db,self.chat,UID)
        self.assertIn('remote',self.hook())

    def test_short_interjection_survives_long_answers(self):
        for n in (350,12000,16000):
            for note in ('停','只看成本'):
                self.chat=uuid4().hex[:24]
                prompts=[]
                job=self.job(rounds=2)
                def fake(member,message,native,root):
                    prompts.append(message)
                    if len(prompts)==1:job.interject(self.db,note)
                    return (native or str(uuid4()),'文'*n if len(prompts)==2 else '好')
                with patch.object(pl,'run_cli',side_effect=fake):job.run(self.root)
                self.assertEqual(len(prompts),4)
                for msg in prompts[1:3]:
                    self.assertLessEqual(len(msg),pl.MAX_TEXT)
                    self.assertIn(note,msg)
                self.assertNotIn(note,prompts[3])

    def test_blocked_plans_resume_with_materials_once(self):
        for mode in d.MODES:
            with self.subTest(mode=mode):
                self.chat=uuid4().hex[:24]
                job=self.job(mode,3)
                prompts=[]
                def cli(member,message,native,root):
                    prompts.append(message)
                    return native or str(uuid4()), ('缺资料\n[NEED_USER: 附件]' if member=='codex' and not native else 'ok')
                with patch.object(pl,'run_cli',side_effect=cli):
                    thread=threading.Thread(target=job.run,args=(self.root,),daemon=True)
                    thread.start()
                    try:
                        until=time.monotonic()+4
                        while not job.paused and not job.finished and time.monotonic()<until:time.sleep(.01)
                        self.assertTrue(job.paused and not job.finished)
                        self.assertEqual(len(prompts),2 if mode=='blind' else 1)
                        packet=mat.bundle([dict(name='demo.md',body='packet_marker',partial=False)],[0],'')
                        job.interject(self.db,'补充内容',packet)
                        self.assertTrue(job.paused)
                        job.control('resume')
                        thread.join(5)
                        self.assertTrue(job.finished)
                        self.assertEqual(len(prompts),6)
                        self.assertEqual(sum('packet_marker' in s for s in prompts),2)
                    finally:
                        job.control('stop')
                        thread.join(3)

    def test_catalog_timeout_keeps_cli_defaults(self):
        cat={'codex':[dict(id='demo',default='high',levels=['low','high'])]}
        opt=menu.validate(cat,{'codex':dict(model='demo',effort='')})['codex']
        self.assertEqual(pl.timeout_for(opt),330)
        self.assertEqual(pl.timeout_for(opt,['image']),390)
        self.assertEqual(menu.flags('codex',opt),['--model','demo'])
        explicit=menu.validate(cat,{'codex':dict(model='demo',effort='low')})['codex']
        self.assertEqual(pl.timeout_for(explicit),180)

    @unittest.skipUnless(shutil.which('node'),'Needs Node.js for the offline renderer')
    def test_mathml_engine_is_offline(self):
        script=r"""
const src=require('fs').readFileSync('view.html','utf8');
const vendor=src.match(/<script id="math-engine">([\s\S]*?)<\/script>/);
if(!vendor){console.log('no engine');process.exit(0)}
const vm=require('vm'),ctx={};vm.runInNewContext(vendor[1],ctx);
console.log(ctx.katex.renderToString('\\frac{1}{x^2}',{output:'mathml',trust:false}));
"""
        out=subprocess.check_output(['node','-'],cwd=Path(__file__).parent,input=script.encode(),timeout=8).decode()
        self.assertIn('<mfrac>',out)
        self.assertIn('<msup>',out)

if __name__=='__main__':unittest.main()
