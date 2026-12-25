"""Read-only local media previews. No source paths leave the scanner."""
from pathlib import Path
import io,os,base64,stat,math
IMAGES={'jpg','jpeg','png','webp','bmp','tif','tiff'}
VIDEOS={'mp4','m4v','mov','mkv','webm','avi'}
LIMIT=12
def jpeg(img):
    buf=io.BytesIO()
    for quality in (88,78,64,48):
        buf.seek(0);buf.truncate()
        img.save(buf,'JPEG',quality=quality,optimize=True)
        if buf.tell()<=780000:break
    if buf.tell()>780000:raise ValueError('preview too large')
    return base64.b64encode(buf.getvalue()).decode('ascii')

def picture(f):
    from PIL import Image, ImageOps
    with Image.open(f,formats=['JPEG','PNG','WEBP','BMP','TIFF']) as im:
        w,h=im.size
        if w*h>36000000:raise ValueError()
        im.thumbnail((1800,1800))
        view=ImageOps.exif_transpose(im)
        if 'A' in view.getbands() or 'transparency' in view.info:
            view=view.convert('RGBA')
            bg=Image.new('RGB',view.size,'white')
            bg.paste(view,mask=view.getchannel('A'));view=bg
        return '图片 · %d × %d 像素，附第 1 帧预览。'%(w,h),jpeg(view.convert('RGB'))

def clip(p,f):
    # The decoder accepts local video containers only. Never parse playlists or URLs.
    head=f.read(32)
    if not (head[4:8] in (b'ftyp',b'moov',b'wide',b'mdat',b'free') or
            head.startswith(b'\x1aE\xdf\xa3') or (head[:4]==b'RIFF' and head[8:12]==b'AVI ')):
        raise ValueError('unrecognized container')
    os.environ['OPENCV_FFMPEG_CAPTURE_OPTIONS']='protocol_whitelist;file|format_whitelist;mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi|enable_drefs;0|use_absolute_path;0|threads;2'
    os.environ['OPENCV_IO_ENABLE_OPENEXR']='0'
    from PIL import Image,ImageOps,ImageDraw,ImageFont
    import cv2
    cap=cv2.VideoCapture(str(p),cv2.CAP_FFMPEG)
    try:
        if not cap.isOpened():raise ValueError()
        width=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH));height=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        count=int(cap.get(cv2.CAP_PROP_FRAME_COUNT));rate=cap.get(cv2.CAP_PROP_FPS)
        if min(count,width,height)<=0 or width*height>35000000 or not 0<rate<1000:raise ValueError()
        seconds=count/rate
        if not 0<seconds<=24*3600:raise ValueError()
        portrait=height>width
        n=min(count,8 if portrait else 9)
        cols=min(n,4 if portrait else 3)
        cw,ch=((365,630) if portrait else (540,334))
        sheet=Image.new('RGB',(cw*cols,(ch+30)*math.ceil(n/cols)),'#111722')
        draw=ImageDraw.Draw(sheet)
        try:font=ImageFont.truetype(str(Path(os.environ.get('SYSTEMROOT',r'C:\Windows'))/'Fonts'/'consola.ttf'),20)
        except OSError:font=ImageFont.load_default()
        labels=[]
        for pos in sorted(set(round((count-1)*i/max(n-1,1)) for i in range(n))):
            if pos and not cap.set(cv2.CAP_PROP_POS_FRAMES,pos):continue
            ok,frame=cap.read()
            if not ok or frame is None:continue
            img=Image.fromarray(cv2.cvtColor(frame,cv2.COLOR_BGR2RGB))
            img=ImageOps.contain(img,(cw-4,ch-4))
            i=len(labels);x,y=(i%cols)*cw,(i//cols)*(ch+30)
            sheet.paste(img,(x+(cw-img.width)//2,y+(ch-img.height)//2))
            ts=cap.get(cv2.CAP_PROP_POS_MSEC)/1000.0
            if not math.isfinite(ts) or ts<=0 or ts>seconds:ts=pos/rate
            label=f'{ts:.2f}s'
            draw.text((x+9,y+ch+2),f'{i+1:02}   {label}',font=font,fill='#f5fafc')
            labels.append(label)
        if not labels:raise ValueError()
        return (f'视频 · {width} × {height} 像素 · 约 {seconds:.2f} 秒 · {rate:.3f} fps · {count} 帧。\n'
                f'附 {len(labels)} 个抽样画面，按从左到右、从上到下排列。近似时间点 '+', '.join(labels)+
                '。未提供音频或连续视频，不能断言帧间运动或声音内容。',jpeg(sheet))
    finally:cap.release()

def load(p,st,ext):
    with p.open('rb') as file:
        if not os.path.samestat(st,os.fstat(file.fileno())):raise ValueError('changed')
        kind='video' if ext in VIDEOS else 'image'
        body,data=clip(p,file) if kind=='video' else picture(file)
        after=p.lstat()
        if not os.path.samestat(st,after) or after.st_mtime_ns!=st.st_mtime_ns or after.st_size!=st.st_size:raise ValueError('changed')
    return dict(body=body,picture=data,kind=kind,partial=False)
