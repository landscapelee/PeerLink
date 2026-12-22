import unittest,tempfile,time
from pathlib import Path
from unittest.mock import patch
import peerlink as pl
import group_chat as group

class RoomTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.chat="3"*24
        ctx=pl.database(self.root)
        self.db=ctx.__enter__()
        self.addCleanup(ctx.__exit__,None,None,None)
        pl.timeline(self.db)
        group.setup(self.db)
        self.calls=[]
        s=patch.object(pl,'run_cli',side_effect=self.reply)
        s.start()
        self.addCleanup(s.stop)
    def reply(self,name,msg,native,root):
        self.calls.append((name,msg,native))
        return ('12345678-1234-4567-abcd-12345678901'+str(int(name=='agy')),name+'-reply-'+str(len(self.calls)))
    def post(self,text='test',who='both',first='codex'):
        batch=group.enqueue(self.db,self.chat,text,who,first)
        group.answer(self.root,self.chat,batch)
    def test_both_reply_and_remember(self):
        self.post("出题")
        self.assertIn("codex-reply-1",self.calls[1][1])
        self.post("@Codex 追问")
        self.assertEqual([c[0] for c in self.calls],["codex","agy","codex"])
        self.assertIn("agy-reply-2",self.calls[-1][1])
        self.assertNotIn("codex-reply-1",self.calls[-1][1])
        self.assertIsNotNone(self.calls[-1][2])
        self.post("＠Antigravity，接着说")
        self.assertIn("@Codex 追问",self.calls[-1][1])
        self.assertIn("codex-reply-3",self.calls[-1][1])
        self.assertNotIn("agy-reply-2",self.calls[-1][1])
        self.assertEqual(len(self.calls),4)
        self.assertEqual(len(group.export(self.db)[self.chat]),7)
    def test_mention_and_order(self):
        self.post("a",first="agy")
        self.post("b","codex")
        self.post("c","agy")
        self.post("@所有人 大家好","agy")
        self.assertEqual([x[0] for x in self.calls],['agy','codex','codex','agy','codex','agy'])
        with self.assertRaises(pl.Problem):self.post("@Codex ")
    def test_group_boundaries(self):
        self.post("不会进入新群")
        self.chat="4"*24
        self.post("hi")
        self.assertNotIn("不会进入新群",self.calls[-1][1])
        self.assertIsNone(self.calls[-1][2])
        self.assertNotIn("token",group.export(self.db)[self.chat][0])
    def test_skip_and_busy(self):
        b=group.enqueue(self.db,self.chat,"hi","both","codex")
        with self.assertRaises(pl.Problem):self.post()
        with patch.object(pl,'run_cli',side_effect=lambda *a:(group.skip_pending(self.db,self.chat),self.reply(*a))[1]):
            group.answer(self.root,self.chat,b)
        self.assertEqual(len(self.calls),1)
        self.assertEqual(group.export(self.db)[self.chat][0]['status'],'skipped')
        self.assertFalse(group.busy(self.db,self.chat))
    def test_limit_and_cut(self):
        with patch.object(pl,"run_cli",return_value=("12345678-1234-4567-abcd-123456789012","t"*20000)):
            self.post("old","codex")
        self.post("@agy 需要这句")
        self.assertIn("需要这句",self.calls[0][1])
        self.assertLessEqual(len(self.calls[0][1]),pl.MAX_TEXT)
        self.assertTrue(group.export(self.db)[self.chat][0]["shortened"])
    def test_failure_not_propagated(self):
        with patch.object(pl,'run_cli',side_effect=[pl.Problem("login-error"),('12345678-1234-4567-abcd-123456789012','ok')]) as mock:
            self.post()
            self.assertNotIn("login-error",mock.call_args.args[1])
            self.assertEqual(mock.call_count,2)
        self.assertEqual([p['status'] for p in group.export(self.db)[self.chat]],['ok','error','ok'])
    def test_no_calls_from_model_mentions(self):
        with patch.object(pl,'run_cli',return_value=('12345678-1234-4567-abcd-123456789012','@Codex 继续！')) as m:
            self.post('@Antigravity hello')
            self.assertEqual(m.call_count,1)
    def test_disallow_existing_one_to_one(self):
        pl.ask(self.root,'codex','private',chat=self.chat)
        with self.assertRaises(pl.Problem):self.post()
        self.assertFalse(group.exists(self.db,self.chat))
    def test_expiry(self):
        self.post()
        with self.db:self.db.execute("UPDATE room_posts SET created=1")
        group.setup(self.db)
        self.assertFalse(group.exists(self.db,self.chat))
if __name__=='__main__':unittest.main(verbosity=2)
