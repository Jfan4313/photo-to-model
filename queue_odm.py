"""Fixed, authenticated NAS flight registry. Do not take names or paths from HTTP."""
import hashlib,json,os,contextlib,fcntl,time
from pathlib import Path

def registry(base,mode):
    assert mode in ['trial','full']
    chosen={2,4,6,8,9,11,13,14,20,22,39,44,45,56,60,61}
    rows=[]
    for line in (base/'checks/selected.sha256').read_text().splitlines():
        sha,name=line.split()
        if Path(name).name!=name or not name.endswith('.JPG'): raise ValueError('name')
        if mode=='full' or int(name.split('_')[-2]) in chosen:rows.append((name,sha))
    if len(set(rows))!=(16 if mode=='trial' else 61):raise ValueError('invalid selection')
    opts=json.loads((base/'checks/preset.json').read_text())['options']
    key=hashlib.sha256(json.dumps([rows,opts,'nas-3.6.2-v1']).encode()).hexdigest()[:10]
    return rows,opts,f'DEMO-{mode}-{key}'

def submit(client,b,base,runtime,mode,progress=print):
    import requests_toolbelt as tb
    rows,opts,name=registry(base,mode)
    url=b+'projects/1/tasks/'
    path=runtime/(name+'.json')
    def save(status,id=None):
        tmp=path.with_suffix('.tmp')
        tmp.write_text(json.dumps(dict(name=name,stage=status,id=id,time=int(time.time()))))
        tmp.replace(path)
    with (runtime/'submit.lock').open('a') as lock,contextlib.ExitStack() as stack:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        r=client.get(url,timeout=12);r.raise_for_status()
        tasks=r.json()
        for z in tasks:
            if z['name']==name:
                save('submitted',z['id'])
                return z['id']
        if path.exists(): raise RuntimeError('pending reconciliation')
        if any(z.get('status') in [10,20] for z in tasks):raise RuntimeError('busy')
        progress('核对照片指纹')
        fields=[('name',name),('options',json.dumps(opts)),('auto_processing_node','true')]
        for file,sha in rows:
            p=base/'data/demo/images'/file
            if p.is_symlink(): raise ValueError('symlink')
            f=stack.enter_context(p.open('rb'))
            if hashlib.file_digest(f,'sha256').hexdigest()!=sha:raise ValueError('hash mismatch')
            f.seek(0)
            fields.append(('images',(file,f,'image/jpeg')))
        form=tb.MultipartEncoder(fields=fields)
        save('pending')
        progress('传送航片')
        r=client.post(url,data=form,headers={'Content-Type':form.content_type},timeout=(10,240),allow_redirects=False)
        if 400<=r.status_code<500: path.unlink(missing_ok=True)
        r.raise_for_status()
        job=r.json()['id']
        save('submitted',job)
        return job
