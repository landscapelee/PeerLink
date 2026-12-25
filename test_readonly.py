"""Synthetic media and local-only transport tests. No calls to online models."""
import base64
import hashlib
import io,json,os,sqlite3,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import patch
import peerlink as pl,group_chat as g,discussion as d,file_reader as fr,materials as m,media_transport as tr,peerlink_ui as ui
from PIL import Image
import cv2
import numpy as np
from types import SimpleNamespace

class Visual(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name)
        self.folder=self.home/'资料 项目';self.folder.mkdir()
        self.pic=self.folder/'sample.png'
        Image.new('RGB',(100,80),'orange').save(self.pic)
        self.db=db=sqlite3.connect(self.home/'peerlink.sqlite')
        self.addCleanup(db.close)
        with pl.database(self.home) as conn:pl.timeline(conn)
        g.setup(db);d.setup(db)
        self.chat='a'*24
        self.rows=fr.scan([str(self.pic)])['files']
        self.pkg=m.bundle(self.rows,[0],'')
        self.images=self.pkg['pictures']
    def test_no_original_bytes_or_path(self):
        self.assertEqual(len(self.images),1)
        self.assertNotIn(str(self.folder),str(self.pkg))
        self.assertNotEqual(self.pic.read_bytes(),base64.b64decode(self.images[0]))
        tr.validate(self.images)
    def test_video_metadata_and_readonly(self):
        film=self.folder/'短片.mp4'
        out=cv2.VideoWriter(str(film),cv2.VideoWriter_fourcc(*'mp4v'),6,(120,80))
        self.assertTrue(out.isOpened())
        for i in range(18):out.write(np.full((80,120,3),i*10,dtype=np.uint8))
        out.release()
        def snapshot():
            return {p.name:(p.stat().st_mtime_ns,hashlib.sha256(p.read_bytes()).digest()) for p in self.folder.iterdir()}
        before=snapshot()
        rows=fr.scan([str(self.folder)])['files']
        self.assertEqual(before,snapshot())
        video=next(f for f in rows if f['kind']=='video')
        self.assertIn('未提供音频',video['body'])
        self.assertIn('9 个抽样画面',video['body'])
        self.assertEqual(len(m.bundle(rows,[0,1],'')['pictures']),2)
    def test_no_playlist_or_renamed_binary(self):
        (self.folder/'fake.mp4').write_text('#EXTM3U\nhttp://localhost:80/no\n')
        (self.folder/'secret.jpg').write_bytes(self.pic.read_bytes())
        (self.folder/'bad.jpg').write_bytes(b'not an image')
        files=fr.scan([str(self.folder)])['files']
        self.assertEqual(len(files),1)
    def test_no_hardlink(self):
        os.link(self.pic,self.folder/'alias.png')
        self.assertFalse(fr.scan([str(self.folder)])['files'])
    def test_limit(self):
        for i in range(13):(self.folder/(str(i)+'.png')).write_bytes(self.pic.read_bytes())
        report=fr.scan([str(self.folder)])
        self.assertEqual(len(report['files']),12)
        self.assertEqual(sum(report['skips'].values()),2)
    def test_new_user_input_required(self):
        with patch.object(m,'scan') as scan:
            m.native('!read|'+'e'*24+'|'+base64.b64encode(str(self.folder).encode()).decode(),print)
            self.assertTrue(scan.call_args.kwargs['replace'])
            scan.reset_mock()
            with patch.object(ui,'READER',self.db):
                ui.command(dict(op='read',paths=[str(self.folder)]))
            scan.assert_not_called()
    def test_two_participants_and_history(self):
        with self.db:
            n=d.post(self.db,self.chat,'batch','me','both','hello',0,1)
            m.store(self.db,n,self.pkg)
        self.pic.unlink()
        for who in ('codex','agy'):
            self.assertEqual(m.delivery(self.db,self.chat,who,n+1)[2],self.images)
            self.assertFalse(m.delivery(self.db,'b'*24,who,n+1)[2])
            self.assertFalse(m.delivery(self.db,self.chat,who,n+1,n)[2])
        received=[]
        m.command(dict(op='view_document',chat=self.chat,pid=n),self.db,received.append)
        self.assertEqual(received[0]['pictures'],self.images)
        self.db.row_factory=sqlite3.Row
        with patch.object(ui,'READER',self.db),patch.object(ui,'send'):
            ui.command(dict(op='forget',chat=self.chat))
        self.assertFalse(self.db.execute("SELECT 1 FROM room_previews").fetchone())
    def test_automatic_rounds(self):
        job=d.Discussion(threading.RLock(),self.db,self.chat,'资料','both','codex',2,{},self.pkg)
        with patch.object(pl,'_ask_once',return_value={'text':'ok','conversation':'test'}) as ask,patch.object(d,'GAP',0):
            job.run(self.home)
            self.assertEqual([x.kwargs['pictures'] for x in ask.call_args_list],[self.images,self.images,[],[]])
    def test_single_and_review(self):
        with patch.object(ui,'ROOT',self.home),patch.object(ui,'send'),patch.object(pl,'_ask_once',return_value={'text':'ok','conversation':'test'}) as ask:
            ui.run(self.chat,'codex','检查',True,{},self.pkg)
            self.assertEqual([x.kwargs['pictures'] for x in ask.call_args_list],[self.images,self.images])
    def test_cli_temp_files(self):
        with tr.cli_images(self.home,self.images) as args:
            p=Path(args[1])
            self.assertNotEqual(p.parent,self.folder)
            self.assertEqual(p.read_bytes(),base64.b64decode(self.images[0]))
        self.assertFalse(p.exists())
    def test_picture_only_blocks(self):
        a=tr.content('hello',self.images)
        b=tr.codex_input('hello',self.images)
        self.assertEqual(a[1]['data'],b[1]['url'].split(',')[1])
        with self.assertRaises(pl.Problem):tr.validate(['file:///C:/example.txt'])
    def test_unsupported_requests_denied(self):
        rpc=tr.ACP.__new__(tr.ACP);rpc.i=0
        cmds=[dict(id=4,method='session/request_permission'),dict(id=5,method='fs/write_text_file'),
              dict(id=6,method='terminal/create'),dict(id=1,result={})]
        rpc.proc=SimpleNamespace(stdin=io.BytesIO(),stdout=[json.dumps(c) for c in cmds])
        rpc.call('session/prompt',{'sessionId':'test'},[])
        data=list(map(json.loads,rpc.proc.stdin.getvalue().splitlines()))
        self.assertEqual(data[1]['result']['outcome']['outcome'],'cancelled')
        self.assertTrue(all('error' in x for x in data[2:]))
if __name__=='__main__':unittest.main()
