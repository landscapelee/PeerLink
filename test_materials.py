from pathlib import Path
import json,sqlite3,tempfile,unittest,threading,os,zipfile,io,base64
from unittest.mock import patch
import materials as mat, file_reader as fr,discussion as d,group_chat as g,peerlink as pl,peerlink_ui as ui

class MaterialTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        self.project=self.base/'小项目'
        self.project.mkdir()
        with pl.database(self.base) as db:pl.timeline(db)
        self.db=sqlite3.connect(self.base/'peerlink.sqlite')
        self.addCleanup(self.db.close)
        pl.timeline(self.db);g.setup(self.db);d.setup(self.db)
        self.chat='1'*24
        self.scope='2'*24
        self.addCleanup(mat.BOOKS.clear)
        self.calls=[]
        self.gap=patch.object(d,'GAP',0)
        self.gap.start()
        self.addCleanup(self.gap.stop)
    def fake(self,who,msg,native,root,option=None):
        self.calls.append((who,msg))
        return (native or '12345678-1234-4567-abcd-12345678901'+str(len(self.calls)),'ok')
    def file(self,name,data,codec='utf8'):
        f=self.project/name
        f.parent.mkdir(parents=True,exist_ok=True)
        f.write_text(data,codec)
        return f
    def bundle(self,src='shared',name='data.txt'):
        return mat.bundle([dict(name=name,body=src,partial=False)],[0],'')
    def start(self,packet=None,chat=None,who='both',n=1):
        return d.Discussion(threading.RLock(),self.db,chat or self.chat,'请分析',who,'codex',n,{},packet)
    def test_exclusions(self):
        for f in ['.env','secrets.json','ids.token.txt','node_modules/x.js','.git/config.md','a.png','~$report.docx','build/abc.py']:
            self.file(f,'not for sharing')
        self.file('src/main.py','print("测试")')
        self.file('notes.md','api_key = "fake-credential"')
        report=fr.scan([str(self.project)])
        self.assertEqual([f['name'] for f in report['files']],['小项目/src/main.py'])
        self.assertNotIn('not for sharing',str(report))
        self.assertNotIn(str(self.base),str(report))
    def test_encoding_and_binary(self):
        for i,encoding in enumerate(['utf-16','utf-8-sig','gb18030']):
            self.file(f'{i}.txt','中文字符',encoding)
        self.file('binary.txt','a\x00b')
        r=fr.scan([str(self.project)])
        self.assertEqual([s['body'] for s in r['files']],['中文字符']*3)
    def test_scope(self):
        fake=self.bundle()
        fake['ticket']='3'*24
        mat.BOOKS[self.scope]=dict(packet=fake)
        self.assertIs(fake,mat.packet(dict(scope=self.scope,attachment='3'*24)))
        with self.assertRaises(pl.Problem):mat.packet(dict(scope='4'*24,attachment='3'*24))
        mat.command(dict(op='clear_materials',scope=self.scope),self.db,lambda v:None)
        with self.assertRaises(pl.Problem):mat.packet(dict(scope=self.scope,attachment='3'*24))
    def test_picker(self):
        f=self.file('input.md','示例')
        enc=base64.b64encode(str(f).encode()).decode()
        msgs=[];ev=threading.Event()
        def collect(m):
            msgs.append(m)
            if m['type']=='inventory':ev.set()
        mat.native('!pick|'+self.scope+'|'+enc,collect)
        self.assertTrue(ev.wait(12))
        self.assertEqual(msgs[-1]['files'][0]['name'],'input.md')
        self.assertNotIn('示例',str(msgs))
        mat.command(dict(op='prepare_materials',scope=self.scope,ids=[0]),self.db,collect)
        self.assertIn('示例',msgs[-1]['text'])
    def test_cap(self):
        doc='x'*120000+'指定关键词'+'y'*10000
        r=mat.bundle([dict(name='note.txt',body=doc,partial=False)],[0],'指定关键词')
        self.assertTrue(r['limited'])
        self.assertIn('指定关键词',r['text'])
        self.assertLessEqual(len(r['text']),mat.CAP)
        many=[dict(name=f'part{i}.md',body='内容'*3000,partial=False) for i in range(100)]
        b=mat.bundle(many,list(range(100)),'part87')
        self.assertIn('part87.md',b['text'])
        self.assertLessEqual(len(b['text']),mat.CAP)
        self.assertEqual(b['count'],60)
        self.assertIn('40 个未包含',b['summary'])
    def test_docx_pptx(self):
        for ext,key in [('docx','word/document.xml'),('pptx','ppt/slides/slide1.xml')]:
            raw=io.BytesIO()
            with zipfile.ZipFile(raw,'w') as z:
                z.writestr(key,'<root xmlns="doc"><p><t>hello</t><t>世界</t></p></root>')
            self.assertIn('hello世界',list(fr.extract(raw.getvalue(),ext)))
    def test_zip_guard(self):
        raw=io.BytesIO()
        with zipfile.ZipFile(raw,'w') as z:
            z.writestr('word/document.xml','<!DOCTYPE text><t>abc</t>')
        with self.assertRaises(fr.Omit):list(fr.extract(raw.getvalue(),'docx'))
    def test_both_same_and_not_repeated(self):
        body='start-of-document'+'z'*33000
        with patch.object(pl,'run_cli',self.fake):
            self.start(self.bundle(body),n=2).run(self.base)
            self.start(chat='f'*24).run(self.base)
        self.assertEqual([body in m for _,m in self.calls],[True,True,False,False,False,False])
        data=g.export(self.db);d.details(self.db,data)
        self.assertNotIn(body,str(data))
        self.assertIn('data.txt',str(data[self.chat]))
    def test_mention_then_followup(self):
        with patch.object(pl,'run_cli',self.fake):
            self.start(self.bundle('pending-doc'),who='agy').run(self.base)
            self.start().run(self.base)
        self.assertEqual(['pending-doc' in m for _,m in self.calls],[True,True,False])
    def test_interject(self):
        job=self.start(n=2)
        def add(*args):
            if not self.calls:job.interject(self.db,'补充',self.bundle('inside-file'))
            return self.fake(*args)
        with patch.object(pl,'run_cli',add):job.run(self.base)
        self.assertEqual(['inside-file' in m for _,m in self.calls],[False,True,True,False])
    def test_archive_and_forget(self):
        self.start(self.bundle('unique-content'))
        pid=self.db.execute('SELECT post FROM room_documents').fetchone()[0]
        with self.assertRaises(pl.Problem):mat.command(dict(op='view_document',chat='f'*24,pid=pid),self.db,print)
        self.db.row_factory=sqlite3.Row
        with patch.object(ui,'READER',self.db),patch.object(ui,'send'):
            ui.command(dict(op='forget',chat=self.chat))
        self.assertEqual(self.db.execute('SELECT count(*) FROM room_documents').fetchone()[0],0)
    def test_no_http_or_network_root(self):
        for name in ('../bad','https://example.org','//server/files',str(Path.home())):
            self.assertFalse(fr.valid_root(Path(name)))
    def test_changes_need_refresh(self):
        f=self.file('data.md','alpha')
        rows=fr.scan([str(f)])['files']
        before=mat.bundle(rows,[0],'')
        f.write_text('beta')
        self.assertNotIn('beta',before['text'])
        self.assertIn('beta',mat.bundle(fr.scan([str(f)])['files'],[0],'')['text'])
    def test_selection(self):
        a=self.file('a.md','inside')
        b=self.file('b.md','outside')
        rows=fr.scan([str(a),str(b),str(a)])['files']
        self.assertEqual(len(rows),2)
        self.assertNotIn('outside',mat.bundle(rows,[0],'')['text'])
        with self.assertRaises(pl.Problem):mat.bundle(rows,[-1],'')
    def test_no_legacy_limit_change(self):
        with self.assertRaises(pl.Problem):pl.text_arg('x'*12001)
if __name__=='__main__':unittest.main()
