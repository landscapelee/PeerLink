"""Get available models from each vendor's account-aware CLI. Never query a model."""
import json, re, subprocess, threading
import peerlink as pl

LEVELS=('none','minimal','low','medium','high','xhigh','max')
ID=re.compile(r'[a-zA-Z0-9][A-Za-z0-9_./:-]{0,100}')

def codex_models(opts):
    proc=subprocess.Popen([pl.binary('codex'),'app-server'],stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,**opts)
    expiry=threading.Timer(15,proc.kill)
    expiry.start()
    try:
        def rpc(op,params=None,seq=None):
            req=dict(jsonrpc='2.0',method=op,params=params or {})
            if seq is not None:req['id']=seq
            proc.stdin.write((json.dumps(req)+'\n').encode())
            proc.stdin.flush()
            if seq is None:return
            for line in proc.stdout:
                row=json.loads(line)
                if row.get('id')==seq:return row['result']
            raise RuntimeError('No response from model/list')
        rpc('initialize',dict(clientInfo=dict(name='peerlink',version='1.4.0')),1)
        rpc('initialized')
        res=rpc('model/list',dict(limit=100),2)
        items=[]
        for m in res['data']:
            code=m.get('model') or m['id']
            if not ID.fullmatch(code) or m.get('hidden'):continue
            levels=[v['reasoningEffort'] for v in m.get('supportedReasoningEfforts',[])
                    if v['reasoningEffort'] in LEVELS]
            items.append(dict(id=code,name=m.get('displayName') or code,levels=levels,
                              default=m.get('defaultReasoningEffort') if m.get('defaultReasoningEffort') in levels else ''))
        return items
    finally:
        expiry.cancel()
        try:
            proc.stdin.close()
            proc.wait(timeout=1)
        except (OSError,subprocess.TimeoutExpired):
            proc.kill()
            proc.wait(timeout=4)
        proc.stdout.close()

def agy_models(text):
    groups={}
    for line in text.splitlines():
        fields=line.strip().split('\t',1)
        if len(fields)!=2 or not ID.fullmatch(fields[0]):continue
        code,label=fields
        base,_,level=code.rpartition('-')
        if level in LEVELS and label.lower().endswith(' ('+level+')'):
            item=groups.setdefault(base,dict(id=base,name=label.rsplit(' (',1)[0],levels=[],default=''))
            if not item['levels']:item['default']=level
            if level not in item['levels']:item['levels'].append(level)
            item['levels'].sort(key=LEVELS.index)
        else:
            groups[code]=dict(id=code,name=label,levels=[],default='')
    return list(groups.values())

def read(root,who):
    cwd=root/'empty'
    cwd.mkdir(mode=0o700,parents=True,exist_ok=True)
    opts=dict(env=pl.child_env(),cwd=cwd,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if who=='codex':return codex_models(opts)
    result=subprocess.run([pl.binary('agy'),'models'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                          timeout=15,check=True,**opts)
    return agy_models(result.stdout.decode('utf8'))

def validate(catalog,selection):
    result={}
    if not isinstance(selection,dict):raise pl.Problem("请选择模型。")
    for who in pl.NAMES:
        opt=selection.get(who,{})
        if not isinstance(opt,dict):raise pl.Problem("模型设置无效。")
        model=opt.get('model','')
        effort=opt.get('effort','')
        if not model and not effort:continue
        item=next((o for o in catalog.get(who,[]) if o['id']==model),None)
        if not item or not ID.fullmatch(model) or (effort and effort not in LEVELS) or (
                effort and effort not in item['levels']) or (who=='agy' and item['levels'] and not effort):
            raise pl.Problem("该模型或思考强度不可用，请刷新列表并重新选择。")
        result[who]=dict(model=model,effort=effort)
        # Keep the CLI choice implicit. Derive the timeout from the current catalog.
        if not effort and item.get('default') in item['levels']:
            result[who]['timeout_effort']=item['default']
    return result

def flags(who,opt):
    if not opt:return []
    model,effort=opt['model'],opt['effort']
    if not ID.fullmatch(model) or (effort and effort not in LEVELS):raise pl.Problem("模型设置无效。")
    if who=='agy':
        return ['--model',model+('-'+effort if effort else '')]
    return ['--model',model]+(['-c','model_reasoning_effort="'+effort+'"'] if effort else [])
