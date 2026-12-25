"""Render only a private copy. No user path is passed to Office or to either model."""
from contextlib import contextmanager
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from xml.etree import ElementTree as ET
import zipfile

import visual_reader as visual

MAX_PAGES=120
MAX_JPEG=32*1024*1024


def offline_copy(raw):
    """Drop linked media and hyperlinks from a prechecked OOXML archive."""
    out=io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as src,zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED,compresslevel=1) as dst:
        for entry in src.infolist():
            name=entry.filename
            if entry.is_dir():continue
            if name.startswith(('/','\\')) or '\\' in name or '..' in name.split('/') or ':' in name:
                raise ValueError('non-local member')
            data=src.read(entry)
            if name.lower().endswith(('.xml','.rels')) and b'<!DOCTYPE' in data.replace(b'\0',b''):
                raise ValueError('DTD')
            if name.lower().endswith('.rels'):
                root=ET.fromstring(data)
                before=len(root)
                for rel in list(root):
                    target=rel.get('Target','').strip()
                    if (rel.get('TargetMode','').lower()=='external' or ':' in target or
                            '\\' in target or target.startswith('//')):
                        root.remove(rel)
                if len(root)!=before:
                    ET.register_namespace('','http://schemas.openxmlformats.org/package/2006/relationships')
                    data=ET.tostring(root,encoding='utf-8',xml_declaration=True)
            dst.writestr(name,data)
    return out.getvalue()


@contextmanager
def convert(raw,ext,cap,deadline):
    # Use only the machine installation, never an executable from a document folder.
    import pypdfium2 as pdf
    program=Path(os.environ.get('ProgramW6432',os.environ.get('ProgramFiles',r'C:\Program Files')))/'LibreOffice'/'program'
    worker=Path(__file__).resolve().with_name('slide_export.py')
    if not (program/'python.exe').is_file():raise FileNotFoundError('LibreOffice')
    with tempfile.TemporaryDirectory(prefix='PeerLink-slides-',ignore_cleanup_errors=True) as private:
        tmp=Path(private).resolve()
        source=tmp/('input.'+ext)
        source.write_bytes(offline_copy(raw) if ext=='pptx' else raw)
        left=deadline-time.monotonic()
        if left<3:raise TimeoutError()
        env={k:v for k,v in os.environ.items() if k.upper() in (
            'WINDIR','SYSTEMROOT','SYSTEMDRIVE','USERPROFILE','LOCALAPPDATA','APPDATA',
            'PROGRAMDATA','PROGRAMFILES','PROGRAMFILES(X86)','USERNAME','COMPUTERNAME','USERDOMAIN','COMSPEC')}
        env.update(TEMP=private,TMP=private,PATH=str(program)+os.pathsep+str(Path(os.environ['SYSTEMROOT'])/'System32'),
                   SAL_DISABLE_OPENCL='1',SAL_DISABLESKIA='1',SAL_DISABLEGL='1')
        subprocess.run([str(program/'python.exe'),'-I','-B',str(worker),str(program),str(source),str(cap)],
                       stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                       cwd=program,env=env,check=True,timeout=min(48,left),
                       creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        numbers=json.loads((tmp/'pages.json').read_text(encoding='ascii'))
        with pdf.PdfDocument(str(tmp/'slides.pdf')) as doc:
            if len(doc)!=min(cap,len(numbers)) or not numbers:
                raise ValueError('slide numbering mismatch')
            yield doc,numbers


def render(raw,ext,name,budget,deadline,secret):
    """Bound the per-scan cache separately from the send-time picture limit."""
    cap=min(MAX_PAGES,budget['pages'])
    if cap<=0 or budget['bytes']<=0 or time.monotonic()>=deadline:raise TimeoutError()
    rows=[]
    with convert(raw,ext,cap,deadline) as (doc,numbers):
        for i in range(len(doc)):
            if time.monotonic()>=deadline:break
            page=doc[i]
            try:
                w,h=page.get_size()
                if not (1<=min(w,h)<=max(w,h)<=20000):raise ValueError('invalid slide dimensions')
                text=page.get_textpage()
                try:body=text.get_text_bounded().replace('\x00','').replace('\r\n','\n').strip()
                finally:text.close()
                if secret.search(body):raise SensitivePage()
                bitmap=page.render(scale=1680/max(w,h))
                try:data=visual.jpeg(bitmap.to_pil().convert('RGB'))
                finally:bitmap.close()
            finally:page.close()
            if len(data)>budget['bytes']:break
            budget['bytes']-=len(data)
            budget['pages']-=1
            rows.append(dict(name=f'{name} · 第 {numbers[i]} 页',kind='slide',picture=data,
                             body=body[:32000] or '本页无可提取文字，请查看整页画面。',
                             partial=len(body)>32000))
        if not rows:raise TimeoutError()
        return rows,len(numbers)-len(rows)


class SensitivePage(Exception):
    pass
