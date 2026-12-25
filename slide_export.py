"""Runs under LibreOffice's own Python, in a private, short-lived profile."""
import ctypes
from ctypes import wintypes as wt
import json
from pathlib import Path
import secrets
import subprocess
import sys
import time


def bind_lifetime():
    # This worker and its children share a job. The last job handle belongs
    # to this worker, so timing out the worker also closes its office process.
    class Basic(ctypes.Structure):
        _fields_ = [('process',ctypes.c_int64), ('job',ctypes.c_int64), ('flags',wt.DWORD),
                    ('minimum',ctypes.c_size_t), ('maximum',ctypes.c_size_t), ('active',wt.DWORD),
                    ('affinity',ctypes.c_size_t), ('priority',wt.DWORD), ('scheduling',wt.DWORD)]
    class Limits(ctypes.Structure):
        _fields_ = [('basic',Basic), ('io',ctypes.c_uint64*6), ('memory',ctypes.c_size_t*4)]
    api=ctypes.WinDLL('kernel32',use_last_error=True)
    api.CreateJobObjectW.restype=wt.HANDLE
    api.GetCurrentProcess.restype=wt.HANDLE
    api.AssignProcessToJobObject.argtypes=[wt.HANDLE,wt.HANDLE]
    api.SetInformationJobObject.argtypes=[wt.HANDLE,ctypes.c_int,ctypes.c_void_p,wt.DWORD]
    handle=api.CreateJobObjectW(None,None)
    limits=Limits()
    limits.basic.flags=0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not (handle and api.SetInformationJobObject(handle,9,ctypes.byref(limits),ctypes.sizeof(limits))
            and api.AssignProcessToJobObject(handle,api.GetCurrentProcess())):
        raise ctypes.WinError(ctypes.get_last_error())


def export(program, source, cap):
    bind_lifetime()
    sys.path.insert(0,str(program))
    import uno
    from com.sun.star.beans import PropertyValue
    from com.sun.star.document.MacroExecMode import NEVER_EXECUTE
    from com.sun.star.document.UpdateDocMode import NO_UPDATE
    def props(**items):
        return tuple(PropertyValue(Name=k,Value=v) for k,v in items.items())
    tmp=source.parent
    pipe='pipe,name=PeerLink'+secrets.token_hex(16)+';urp;'
    proc=subprocess.Popen([str(program/'soffice.com'),'-env:UserInstallation='+(tmp/'profile').as_uri(),
                           '--headless','--nologo','--norestore','--nodefault','--nofirststartwizard',
                           '--accept='+pipe+'StarOffice.ComponentContext'],
                          cwd=tmp,stdin=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
    local=uno.getComponentContext()
    resolver=local.ServiceManager.createInstanceWithContext('com.sun.star.bridge.UnoUrlResolver',local)
    for _ in range(330):
        try:
            ctx=resolver.resolve('uno:'+pipe+'StarOffice.ComponentContext')
            break
        except Exception:
            if proc.poll() is not None:raise
            time.sleep(.1)
    else:raise TimeoutError()
    desktop=ctx.ServiceManager.createInstanceWithContext('com.sun.star.frame.Desktop',ctx)
    doc=None
    try:
        opts=props(Hidden=True,ReadOnly=True,Silent=True,AsTemplate=False,
                   MacroExecutionMode=uno.Any('short',NEVER_EXECUTE),UpdateDocMode=uno.Any('short',NO_UPDATE),
                   FilterName='MS PowerPoint 97' if source.suffix=='.ppt' else 'Impress MS PowerPoint 2007 XML')
        doc=desktop.loadComponentFromURL(source.as_uri(),'_blank',0,opts)
        if not doc or not doc.supportsService('com.sun.star.presentation.PresentationDocument'):
            raise ValueError('not a presentation')
        slides=doc.getDrawPages()
        visible=[i+1 for i in range(slides.Count) if slides.getByIndex(i).Visible]
        if not visible:raise ValueError('no visible pages')
        selected=visible[:cap]
        config=props(ExportHiddenSlides=False,ExportNotesPages=False,ExportOnlyNotesPages=False,
                     ExportBookmarks=False,ExportFormFields=False,UseLosslessCompression=False,
                     ReduceImageResolution=True,MaxImageResolution=150,
                     PageRange=','.join(map(str,selected)))
        doc.storeToURL((tmp/'slides.pdf').as_uri(),props(FilterName='impress_pdf_Export',
                       FilterData=uno.Any('[]com.sun.star.beans.PropertyValue',config)))
        (tmp/'pages.json').write_text(json.dumps(visible),encoding='ascii')
    finally:
        if doc:doc.close(True)
        desktop.terminate()
        proc.wait(timeout=5)


if __name__=='__main__':
    export(Path(sys.argv[1]),Path(sys.argv[2]),int(sys.argv[3]))
