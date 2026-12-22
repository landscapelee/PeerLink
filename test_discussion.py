import unittest,tempfile,threading,time,json,sqlite3
from pathlib import Path
from unittest.mock import patch
import peerlink as pl
import group_chat as g
import discussion as d
import model_menu as m
import peerlink_ui as ui

class DiscussionTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.db=sqlite3.connect(self.root/'peerlink.sqlite')
        self.addCleanup(self.db.close)
        pl.timeline(self.db)
        g.setup(self.db)
        d.setup(self.db)
        self.chat='b'*24
        self.lock=threading.RLock()
        self.history=[]
        self.opt={'agy':dict(model='example-peer',effort='medium'),
                  'codex':dict(model='example-model',effort='low')}
        self.pause=patch.object(d,'GAP',0)
        self.pause.start()
        self.addCleanup(self.pause.stop)
    def make(self,rounds=2,text='start',first='codex'):
        return d.Discussion(self.lock,self.db,self.chat,text,'both',first,rounds,self.opt)
    def fake(self,target,message,native,root,option=None):
        self.history.append((target,message,native,option))
        return (native or ('12345678-1234-4567-abcd-12345678901'+str(len(self.history))),f'output{len(self.history)} @Codex')
    def test_bounded(self):
        job=self.make(first='agy')
        with patch.object(pl,'run_cli',self.fake):job.run(self.root)
        self.assertEqual([v[0] for v in self.history],['agy','codex']*2)
        for i,(target,q,native,o) in enumerate(self.history):
            self.assertEqual(o,self.opt[target])
            if i:self.assertIn('output'+str(i),q)
            self.assertEqual(bool(native),i>=2)
        self.assertEqual(job.state()['done'],4)
        data=g.export(self.db)
        d.details(self.db,data)
        self.assertEqual(data[self.chat][0]['number'],2)
        self.assertNotIn('12345678-',json.dumps(data))
    def test_mention(self):
        job=self.make(10,'@Antigravity 你好')
        with patch.object(pl,'run_cli',self.fake):job.run(self.root)
        self.assertEqual([v[0] for v in self.history],['agy'])
    def test_pause_interject(self):
        job=self.make()
        started=threading.Event()
        release=threading.Event()
        def slow(*args):
            if not self.history:
                started.set()
                release.wait(3)
            return self.fake(*args)
        with patch.object(pl,'run_cli',slow):
            w=threading.Thread(target=job.run,args=(self.root,),daemon=True)
            w.start()
            try:
                self.assertTrue(started.wait(3))
                job.control('pause')
                self.assertEqual(job.interject(self.db,'插入01'),'agy')
                release.set()
                for _ in range(100):
                    if not job.running:break
                    time.sleep(.01)
                self.assertFalse(job.running)
                self.assertEqual(job.state()['done'],1)
                self.assertTrue(job.paused)
                job.interject(self.db,'插入02')
            finally:
                release.set()
                job.control('resume')
                w.join(5)
        self.assertEqual(len(self.history),4)
        for note in ['插入01','插入02']:
            self.assertNotIn(note,self.history[0][1])
            self.assertIn(note,self.history[1][1])
            self.assertIn(note,self.history[2][1])
            self.assertNotIn(note,self.history[3][1])
    def test_stop_during(self):
        job=self.make(10)
        def end(*args):
            job.control('stop')
            return self.fake(*args)
        with patch.object(pl,'run_cli',end):job.run(self.root)
        self.assertEqual(len(self.history),1)
        self.assertFalse(g.busy(self.db,self.chat))
    def test_stop_paused(self):
        job=self.make(10)
        job.control('pause')
        job.control('stop')
        with patch.object(pl,'run_cli',self.fake):job.run(self.root)
        self.assertFalse(self.history)
    def test_failure(self):
        job=self.make(3)
        with patch.object(pl,'run_cli',side_effect=pl.Problem('失败')) as p:job.run(self.root)
        self.assertEqual(p.call_count,1)
        self.assertEqual(g.export(self.db)[self.chat][0]['status'],'error')
    def test_range(self):
        for count in (0,11,-1,True,1.0,'5'):
            with self.assertRaises(pl.Problem):self.make(count)
        self.assertFalse(g.exists(self.db,self.chat))
    def test_catalog(self):
        items=m.agy_models("a-high\tA (High)\na-low\tA (Low)\nb\tB\n--bad\tX")
        self.assertEqual(items[0]['levels'],['low','high'])
        self.assertEqual(items[1]['levels'],[])
        self.assertEqual(len(items),2)
        for model,effort in [('a','xhigh'),('b','low'),('--a',''),('a','')]:
            with self.assertRaises(pl.Problem):m.validate(dict(agy=items),dict(agy=dict(model=model,effort=effort)))
        d.save(self.db,'prefs',self.opt)
        self.assertEqual(d.load(self.db,'prefs'),self.opt)
    def test_command_args(self):
        for who in ['codex','agy']:
            with patch.object(pl,'check_login'),patch.object(pl,'binary',return_value='stub'),patch.object(pl,'parse_reply'),patch.object(pl.subprocess,'run') as sp:
                pl.run_cli(who,'hi','12345678-1234-4567-abcd-123456789012',self.root,self.opt[who])
                argv=sp.call_args.args[0]
            self.assertIn('--model',argv)
            if who=='codex':
                self.assertIn('model_reasoning_effort="low"',argv)
                self.assertLess(argv.index('--model'),argv.index('resume'))
            else:
                self.assertIn('example-peer-medium',argv)
                self.assertIn('--conversation',argv)
    def test_stale_control(self):
        job=self.make()
        with patch.object(ui,'JOBS',{self.chat:job}):
            with self.assertRaises(pl.Problem):
                ui.command(dict(op='stop',chat=self.chat,batch='old'))
        self.assertFalse(job.stopped)
    def test_last_interjection(self):
        job=self.make(1)
        def note(*args):
            if len(self.history)==1:
                self.assertIsNone(job.interject(self.db,'late message'))
            return self.fake(*args)
        with patch.object(pl,'run_cli',note):job.run(self.root)
        self.assertEqual(len(self.history),2)
        job=self.make(1,'继续')
        with patch.object(pl,'run_cli',self.fake):job.run(self.root)
        for call in self.history[2:]:
            self.assertIn('late message',call[1])
    def test_clip(self):
        job=self.make(1)
        job.interject(self.db,'A'*5000)
        job.interject(self.db,'B'*5000)
        job.interject(self.db,'最新要求')
        with patch.object(pl,'run_cli',self.fake):job.run(self.root)
        self.assertLessEqual(len(self.history[0][1]),pl.MAX_TEXT)
        self.assertIn('最新要求',self.history[0][1])

if __name__=='__main__':unittest.main(verbosity=2)
