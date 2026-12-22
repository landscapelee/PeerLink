import unittest, tempfile, json, io, contextlib, sys, sqlite3, time
from pathlib import Path
from unittest.mock import patch
import peerlink_ui as ui
import peerlink as p

class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        ui.ROOT=Path(t.name)
        self.db=sqlite3.connect(ui.ROOT/'peerlink.sqlite')
        self.db.row_factory=sqlite3.Row
        self.addCleanup(self.db.close)
        with p.database(ui.ROOT) as db:p.timeline(db)
        ui.READER=self.db
        ui.group.setup(self.db)
        ui.WORKING.clear()
        ui.LAST=None
        self.msg=[]
        s=patch.object(ui,'send',side_effect=self.msg.append)
        s.start()
        self.addCleanup(s.stop)
        self.chat='a'*24
    def turns(self):
        ui.snapshot(True)
        return self.msg[-1]['records'][0]['turns']
    @patch.object(p,'run_cli',return_value=('12345678-1234-4567-abcd-123456789012','done'))
    def test_followup(self,m):
        a=p.invoke(ui.ROOT,'codex',True,'peer_ask',{'text':'Hello'})
        p.invoke(ui.ROOT,'codex',True,'peer_ask',{'text':'Hi','conversation':a['conversation']})
        self.assertEqual(len(self.turns()),2)
        self.assertNotIn(a['conversation'],str(self.msg[-1]))
        self.assertEqual('codex',self.turns()[0]['sender'])
    @patch.object(p,'run_cli',return_value=('12345678-1234-4567-abcd-123456789012','done'))
    def test_two_models(self,m):
        ui.run(self.chat,'agy','复核',True)
        self.assertEqual([c.args[0] for c in m.call_args_list],['agy','codex'])
        self.assertEqual([r['kind'] for r in self.turns()],['prompt','review'])
        self.assertIn('done',m.call_args.args[1])
        ui.run(self.chat,'codex','再次',False)
        self.assertTrue(m.call_args.args[2])
        ui.command({'op':'forget','chat':self.chat})
        self.assertEqual(self.msg[-1]['records'],[])
    @patch.object(p,'run_cli',side_effect=p.Problem('模拟失败'))
    def test_failure(self,m):
        ui.run(self.chat,'codex','verify',True)
        self.assertEqual(m.call_count,1)
        self.assertEqual(self.turns()[0]['status'],'error')
    def test_mail(self):
        p.invoke(ui.ROOT,'codex',False,'peer_send',{'room':'x','text':'abc'})
        self.assertEqual(self.turns()[0]['question'],'abc')
    def test_progress(self):
        def slow(*args):
            self.assertEqual(self.turns()[0]['status'],'waiting')
            return ('S','answer')
        with patch.object(p,'run_cli',side_effect=slow):
            ui.run(self.chat,'agy','hi',False)
        self.assertEqual(self.turns()[0]['status'],'ok')
    def test_busy(self):
        ui.WORKING.add(self.chat)
        with self.assertRaises(p.Problem):ui.command(dict(op='forget',chat=self.chat))
        ui.WORKING.clear()

if __name__=='__main__':unittest.main(verbosity=2)
