"""Local regression tests. Synthetic decks only, no service requests."""
import base64, io, json, shutil, subprocess, tempfile, unittest, zipfile
from pathlib import Path
from unittest.mock import patch

import file_reader as fr
import materials as mat
import media_transport as media

HERE = Path(__file__).resolve().parent


def sample(path):
    from pptx import Presentation
    from pptx.util import Inches
    from PIL import Image
    deck = Presentation()
    for i in range(3):
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        if i == 0:
            slide.shapes.add_textbox(Inches(1), Inches(1), Inches(7), Inches(1)).text = 'Alpha 第一页文字'
            slide.notes_slide.notes_text_frame.text = 'PrivateNotes'
        if i == 1:
            slide._element.set('show','0')
            slide.shapes.add_textbox(Inches(1), Inches(1), Inches(7), Inches(1)).text = 'Invisible'
        if i == 2:
            img = io.BytesIO()
            Image.new('RGB',(250,200),'#1494fc').save(img,'PNG')
            slide.shapes.add_picture(img, Inches(2), Inches(1), Inches(6), Inches(5))
    order = deck.slides._sldIdLst
    order.insert(0,order[-1])
    deck.save(path)


class Slides(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=HERE)
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'测试 资料.pptx'

    def test_readonly_visual_and_text(self):
        from PIL import Image
        sample(self.path)
        before = self.path.read_bytes(),self.path.stat().st_mtime_ns
        result = mat.read([str(self.path)])
        self.assertFalse(result['skips'],result['skips'])
        rows = result['files']
        self.assertEqual([r.get('kind') for r in rows],['slide','slide'])
        self.assertIn('第 1 页',rows[0]['name'])
        self.assertIn('第 2 页',rows[1]['name'])
        self.assertIn('Alpha',rows[1]['body'])
        self.assertNotIn('Invisible',str(rows))
        self.assertNotIn('PrivateNotes',str(rows))
        packet = mat.bundle(rows,[0],'')
        self.assertNotIn('Alpha',str(packet))
        self.assertNotIn(str(self.path.parent),str(packet))
        self.assertEqual(len(packet['pictures']),1)
        self.assertEqual(media.content('x',packet['pictures'])[1]['data'],
                         media.codex_input('x',packet['pictures'])[1]['url'].split(',')[1])
        im = Image.open(io.BytesIO(base64.b64decode(packet['pictures'][0])))
        self.assertGreater(im.width,1100)
        r,g,b = im.getpixel((im.width//2,im.height//2))
        self.assertTrue(r<60 and 120<g<190 and b>220)
        self.assertEqual(before,(self.path.read_bytes(),self.path.stat().st_mtime_ns))
        self.assertEqual(list(self.path.parent.iterdir()),[self.path])

    def test_failure_marked_text_only(self):
        sample(self.path)
        with patch('slide_reader.convert',side_effect=OSError()):
            result = fr.scan([str(self.path)])
        self.assertIn('仅文字',str(result['skips']))
        self.assertIn('Alpha',result['files'][0]['body'])
        self.assertNotIn('picture',result['files'][0])
        self.assertNotIn('Invisible',str(result))

    def test_external_relationship_removed_only_on_temporary_copy(self):
        import slide_reader
        from xml.etree import ElementTree as et
        sample(self.path)
        key='ppt/slides/_rels/slide3.xml.rels'
        with zipfile.ZipFile(self.path) as z:
            rels=et.fromstring(z.read(key))
            expected=[r.get('Target') for r in rels]
            et.SubElement(rels,'Relationship',Target='https://example.invalid/image',TargetMode='External')
            data=io.BytesIO()
            with zipfile.ZipFile(data,'w') as rebuilt:
                for name in z.namelist():
                    rebuilt.writestr(name,et.tostring(rels) if name==key else z.read(name))
        with zipfile.ZipFile(io.BytesIO(slide_reader.offline_copy(data.getvalue()))) as safe:
            self.assertEqual([r.get('Target') for r in et.fromstring(safe.read(key))],expected)
        self.assertIn(b'example.invalid',data.getvalue())

    def test_invalid_legacy_ppt(self):
        old=self.path.with_suffix('.ppt')
        old.write_bytes(b'plain text')
        with patch('slide_reader.convert') as convert:
            result=fr.scan([str(old)])
        self.assertFalse(result['files'])
        self.assertIn('旧版 PPT',str(result['skips']))
        convert.assert_not_called()

    def test_dropped_files_over_limit_notify_original_draft(self):
        scope='d'*24
        msgs=[]
        paths=','.join(base64.b64encode(str(i).encode()).decode() for i in range(81))
        mat.native('!pick|'+scope+'|'+paths,msgs.append)
        self.assertEqual(msgs[-1]['type'],'material_error')
        self.assertEqual(msgs[-1]['scope'],scope)
        self.assertNotIn(scope,mat.SCANNING)

    def test_no_macro_or_credentials(self):
        for unsafe in ['macros','credentials']:
            with zipfile.ZipFile(self.path,'w') as z:
                if unsafe=='macros':z.writestr('ppt/vbaProject.bin',b'blocked')
                z.writestr('ppt/slides/slide1.xml','<root xmlns="doc"><p><t>api_key = fake-credential</t></p></root>')
            with patch('slide_reader.convert') as convert:
                self.assertFalse(fr.scan([str(self.path)])['files'])
                convert.assert_not_called()

    def test_limit_rejected_before_ticket(self):
        rows = [dict(name=f'{i}',kind='slide',picture='x',body='caption',partial=False) for i in range(13)]
        with self.assertRaisesRegex(mat.pl.Problem,'12'):
            mat.bundle(rows,list(range(13)),'')
        self.assertEqual(len(mat.bundle(rows,list(range(1,13)),'')['pictures']),12)


@unittest.skipUnless(shutil.which('node'),'requires node')
class Drag(unittest.TestCase):
    def test_uses_real_file_handles(self):
        src = (HERE/'view.html').read_text(encoding='utf8')
        code = src[src.index('function setupDrop('):src.index('setupDrop();')]
        js = """
const assert = require('assert'), events={}, messages=[], output=[];
const $=id=>({hidden:false,open:false,classList:{toggle(){}}});
const document={querySelector:()=>null,body:{classList:{toggle(){}}}};
const window={addEventListener:(n,f)=>events[n]=f};
const bridge={postMessageWithAdditionalObjects:(m,files)=>output.push([m,files])};
let ready=true,sending=false,book={scope:'a'.repeat(24)};
const say=m=>messages.push(m),getShelf=()=>book,refreshComposer=()=>{};
""" + code + """
setupDrop();
let blocked=0;
const files=[{name:'deck.pptx'},{name:'sample.txt'}];
const e={isTrusted:true,dataTransfer:{files,types:['Files']},preventDefault(){blocked++}};
events.dragover(e);
events.drop(e);
assert.deepStrictEqual(output,[['drop|'+book.scope,files]]);
assert.ok(blocked>=2);
book.loading=true;events.drop(e);book.loading=false;
events.drop({...e,isTrusted:false});
events.drop({...e,dataTransfer:{types:['text/plain'],files:[]}});
assert.strictEqual(output.length,1);
"""
        subprocess.run(['node','-'],input=js.encode('utf8'),check=True,timeout=10)

if __name__=='__main__':unittest.main()
