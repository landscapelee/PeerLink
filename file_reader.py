"""Read supported documents offline. Runs in a separate, time-limited process."""
from __future__ import annotations
from collections import Counter
from pathlib import Path
import io, json, os, re, stat, sys, zipfile
import xml.etree.ElementTree as ET

TEXT=set(('txt md markdown rst adoc tex bib bbl log csv tsv json jsonc jsonl geojson xml html htm css scss less svg '
          'yaml yml ini toml cfg sql graphql proto py pyw ipynb r rmd m jl lua pl c h cc cpp hpp cs java kotlin kt '
          'swift go rs dart php rb scala sh ps1 cmd bat js mjs cjs jsx ts tsx vue svelte gradle cmake f90 f for '
          'v vhd zig asm mod conf properties diff patch typ mdx qmd clj cu cuh').split())
DOCS={'docx','pptx','xlsx','pdf'}
BLOCK=set(('.git .svn .hg .idea .vscode .codex .gemini .ssh .aws .gnupg .venv venv env __pycache__ '
           'node_modules vendor bower_components dist target build bin obj .next out coverage site-packages '
           'appdata windows programdata $recycle.bin system32 system32config').split())
SENSITIVE=re.compile(r'(^|[._ -])(auth|credentials?|secrets?|tokens?|passwords?|passwd|api[ _-]?key|private[ _-]?key|'
                     r'cookies?|keyring|id_rsa|id_ed25519|kubeconfig|keystore|oauth|client_secret|service[-_]account)([._ -]|$)|密钥|密码|口令|凭证',re.I)
LEAK=re.compile(r'-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|\b(?:sk-(?:proj-)?[A-Za-z0-9_-]{18,}|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[A-Z0-9]{16}|AIza[A-Za-z0-9_-]{32,})|'
                r'(?im:^\s*["\']?(?:\w*api[_-]?key|access[_-]?token|refresh[_-]?token|password|client[_-]?secret|private[_-]?key|authorization|secret[_-]?key)["\']?\s*[:=]\s*["\']?[^\s$<>{}]{5,})')
MAX_ONE=420000
MAX_ALL=4000000
MAX_FILES=600
MAX_BYTES=64*1024*1024

class Omit(Exception):pass

def unsafe(p):
    name=p.name.lower()
    if name.startswith(('.','~$')) or name in BLOCK or name.endswith(('.min.js','.min.css','-lock.json')) or SENSITIVE.search(name):
        return True
    st=p.lstat()
    return bool(stat.S_ISLNK(st.st_mode) or getattr(st,'st_file_attributes',0)&(2|4|1024|4096|0x40000|0x400000))

def valid_root(p):
    if not p.is_absolute() or '..' in p.parts or str(p).startswith(('//','\\\\')):return False
    if os.name=='nt':
        import ctypes
        if len(p.drive)!=2 or ':' in str(p)[2:] or ctypes.windll.kernel32.GetDriveTypeW(p.anchor) not in (2,3,6):return False
    if p==Path(p.anchor) or p==Path.home():return False
    if any(unsafe(q) for q in [p,*p.parents] if q!=Path(q.anchor)):return False
    return True

def plain(raw):
    enc=('utf-16',) if raw.startswith((b'\xff\xfe',b'\xfe\xff')) else ('utf-8-sig','gb18030')
    for encoding in enc:
        try:s=raw.decode(encoding)
        except UnicodeError:continue
        if '\x00' in s or len(re.findall(r'[\x01-\x08\x0b\x0c\x0e-\x1f]',s))>max(3,len(s)//500):break
        return s
    raise Omit('二进制或编码不支持')

def office(raw,ext):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        entries=z.infolist()
        if len(entries)>3800 or sum(e.file_size for e in entries)>72*1024*1024 or any(e.file_size>30*1024*1024 for e in entries):
            raise Omit('文档展开过大')
        if any(e.filename.lower().endswith('vbaproject.bin') for e in entries):raise Omit('包含宏')
        def xml(key):
            data=z.read(key)
            if b'<!DOCTYPE' in data or b'<!ENTITY' in data:raise Omit('不支持的 XML')
            return ET.fromstring(data)
        if ext=='xlsx':
            strings=[]
            if 'xl/sharedStrings.xml' in z.namelist():
                for si in xml('xl/sharedStrings.xml'):
                    strings.append(''.join(t.text or '' for t in si.findall('.//{*}t')))
            book=xml('xl/workbook.xml')
            rels={r.get('Id'):r.get('Target','') for r in xml('xl/_rels/workbook.xml.rels')}
            for sh in book.findall('.//{*}sheet'):
                if sh.get('state','visible')!='visible':continue
                rid=next((v for k,v in sh.attrib.items() if k.endswith('}id')),'')
                key=rels.get(rid,'')
                key=key.lstrip('/') if key.startswith('/') else 'xl/'+key
                if not key.startswith('xl/worksheets/') or '..' in key:continue
                yield '【工作表 '+sh.get('name','')+'】'
                sheet=xml(key)
                hidden=[(int(c.get('min')),int(c.get('max'))) for c in sheet.findall('.//{*}col') if c.get('hidden') in ('1','true')]
                for row in sheet.findall('.//{*}sheetData/{*}row'):
                    if row.get('hidden') in ('1','true'):continue
                    cells=[]
                    for c in row.findall('{*}c'):
                        ref=c.get('r','')
                        col=0
                        for x in ref:
                            if x.isalpha():col=26*col+ord(x)-64
                        if any(a<=col<=b for a,b in hidden):continue
                        v=c.findtext('{*}v','') or ''
                        if c.get('t')=='s' and v:v=strings[int(v)]
                        elif c.get('t')=='inlineStr':v=''.join(t.text or '' for t in c.findall('.//{*}t'))
                        elif not v and c.findtext('{*}f'):v='='+c.findtext('{*}f')
                        if v:cells.append(ref+'='+v)
                    if cells:yield '\t'.join(cells)
            return
        if ext=='docx':keys=['word/document.xml']
        else:keys=sorted((k for k in z.namelist() if re.fullmatch(r'ppt/slides/slide\d+\.xml',k)),
                         key=lambda k:int(re.search(r'(\d+)\.xml$',k)[1]))
        for key in keys:
            root=xml(key)
            if ext=='pptx':
                if root.get('show') in ('0','false'):continue
                yield '【幻灯片 '+re.search(r'(\d+)\.xml$',key)[1]+'】'
            for p in root.findall('.//{*}p'):
                line=''.join((x.text or '') if x.tag.endswith('}t') else ' ' for x in p.iter()
                             if x.tag.endswith(('}t','}tab','}br')))
                if line.strip():yield line

def extract(raw,ext):
    if ext=='pdf':
        import logging
        logging.disable(logging.CRITICAL)
        from pypdf import PdfReader
        reader=PdfReader(io.BytesIO(raw),strict=False)
        if reader.is_encrypted:raise Omit('加密文档')
        for i,page in enumerate(reader.pages):
            t=(page.extract_text() or '').strip()
            if t:yield '【第 '+str(i+1)+' 页】\n'+t
    elif ext in DOCS:yield from office(raw,ext)
    else:
        text=plain(raw).replace('\r\n','\n').replace('\r','\n')
        if ext=='ipynb':
            for c in json.loads(text).get('cells',[]):yield ''.join(c.get('source',[]))
        else:yield text

def scan(roots):
    skips=Counter()
    files=[]
    seen=set()
    total=used=count=0
    def walk(p,name,depth):
        nonlocal used,total,count
        count+=1
        if count>7000 or len(files)>=MAX_FILES or used>=MAX_BYTES or total>=MAX_ALL:
            raise OverflowError()
        try:
            if depth>14 or unsafe(p):raise Omit('已排除的目录或文件')
            st=p.lstat()
            key=(st.st_dev,st.st_ino) if st.st_ino else str(p)
            if key in seen:return
            seen.add(key)
            if stat.S_ISDIR(st.st_mode):
                if depth==0 and p.name.casefold() in ('users','program files','program files (x86)'):raise Omit('系统目录')
                entries=[]
                with os.scandir(p) as stream:
                    for e in stream:
                        entries.append(e)
                        if len(entries)>7000:raise Omit('目录项目过多')
                for entry in sorted(entries,key=lambda e:(e.is_dir(follow_symlinks=False),not e.name.lower().startswith('readme'),e.name.lower())):
                    walk(Path(entry.path),name+'/'+entry.name,depth+1)
                return
            if not stat.S_ISREG(st.st_mode) or st.st_nlink>1:raise Omit('链接或特殊文件')
            ext=p.suffix.lower().lstrip('.')
            if ext not in TEXT|DOCS and p.name.lower() not in ('readme','makefile','dockerfile','license'):
                raise Omit('格式不支持')
            limit=(20 if ext in DOCS else 4)*1024*1024
            if st.st_size>limit or used+st.st_size>MAX_BYTES:raise Omit('文件过大')
            if not valid_root(p):raise Omit('路径不支持')
            with p.open('rb') as f:
                if not os.path.samestat(st,os.fstat(f.fileno())):raise Omit('文件已改变')
                raw=f.read(limit+1)
            used+=len(raw)
            if len(raw)>limit:raise Omit('文件过大')
            lines=[]
            size=0
            cap=min(MAX_ONE,MAX_ALL-total)
            for line in extract(raw,ext):
                if LEAK.search(line):raise Omit('可能含密钥')
                lines.append(line[:cap+1])
                size+=len(line)+1
                if size>cap:break
            content='\n'.join(lines).replace('\0','').strip()
            if not content:raise Omit('空文件或无可提取文字')
            if LEAK.search(content):raise Omit('可能含密钥')
            files.append(dict(name=name,body=content[:cap],partial=len(content)>cap or size>cap+1))
            total+=min(len(content),cap)
        except Omit as e:skips[str(e)]+=1
        except (OSError,PermissionError):skips['不可访问']+=1
        except Exception:skips['读取失败或格式异常']+=1
    try:
        for original in roots:
            p=Path(original)
            try:
                if valid_root(p):walk(p,p.name,0)
                else:skips['敏感、隐藏或非本地路径']+=1
            except OSError:skips['不可访问']+=1
    except OverflowError:skips['达到扫描上限，剩余项目未读取']+=1
    return dict(files=files,skips=skips)

if __name__=='__main__':
    request=json.loads(sys.stdin.buffer.read())
    result=scan(request)
    sys.stdout.buffer.write(json.dumps(result,ensure_ascii=False).encode('utf8','replace'))
