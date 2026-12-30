"""Read-only progress estimates for the NAS browser. No changes to worker files."""
import math
import re
from pathlib import Path

# 61-image standard CPU run on four threads, plus the 32-image transfer run.
# Cost estimates for large flights are deliberately broad, especially for bundle adjustment.
STAGES = ('verify','features','match','map','stereo','subject','terrain','texture','export','validate')
BLOCK = re.compile(r'Processing block \[(\d+)/(\d+)\]')
BLOCK_SECONDS = re.compile(r'feature_matching\.cc:\d+\] in ([\d.]+)s')
FRAME = re.compile(r'Registering image #\d+ \(num_reg_frames=(\d+)\)')


def counts(folder, item, progress):
    stage = item['stage']
    if stage not in ('features','match','map','stereo'):
        return {}
    log = folder/('attempt-%d.log'%item['attempt'])
    try:
        with log.open('rb') as stream:
            stream.seek(max(0,stream.seek(0,2)-32768))
            text=stream.read().decode(errors='replace')
    except FileNotFoundError:
        return {}
    if stage=='match':
        blocks=BLOCK.findall(text)
        if not blocks:
            return {}
        index,total=map(int,blocks[-1])
        times=[float(s) for s in BLOCK_SECONDS.findall(text)]
        # A block announcement indicates the start of that block.
        done=min(total,index-1+int(text.rfind('] in ')>text.rfind('Processing block [')))
        result=dict(count=done,total=total,unit='批',current=index)
        if times:
            result['blockSeconds']=sum(times)/len(times)
        return result
    if stage=='map':
        matches=FRAME.findall(text)
        if matches:
            return dict(count=int(matches[-1]),total=progress.get('originals',0),unit='张')
        return {}
    pattern=r'Processed file \[(\d+)/(\d+)\]' if stage=='features' else r'STAGE 多视立体 (\d+) / (\d+)'
    matches=re.findall(pattern,text)
    if not matches:
        return {}
    count,total=map(int,matches[-1])
    return dict(count=count,total=total,unit='张' if stage=='features' else '组')


def estimate(item,progress,work):
    """Predict remaining stage durations, using observed rates when available."""
    if item['status']!='running':
        return None
    stage=item['stage']
    if stage not in STAGES:
        return None
    n=progress.get('originals') or item.get('photoCount')
    if not n:
        return None
    level=item['level']
    threads=max(1,item['threads'])
    ratio=n/61
    resolution=(1280,1760,2200,2720,3400)[level]/2200
    concurrency=(4/threads)**.56
    # A larger flight requires more global adjustment passes and more observations per pass.
    typical_map=63.33*ratio**1.4*concurrency*resolution**.65
    map_low=63.33*ratio**1.2*concurrency**.65*resolution**.5
    map_high=63.33*ratio**1.65*concurrency**.95*resolution
    if ratio<1:
        map_low,map_high=min(map_low,typical_map*.65),max(map_high,typical_map*1.5)
    stereo=28.75*ratio*(min(4/threads,2)**.4)*resolution**1.3
    scene=44*max(.6,ratio**.55)*resolution**.5
    expected={
        'verify':n*.29,'features':68.1*ratio*concurrency*resolution**1.5,
        'match':19.81*ratio*concurrency*resolution**2,
        'map':typical_map,'stereo':stereo,'subject':85,'terrain':scene*.28,
        'texture':scene*.42,'export':scene*.24,'validate':scene*.06}
    done=set(item.get('completed',[]))
    elapsed=max(0,item.get('elapsed',0))
    seconds=progress.get('seconds',{})
    past=sum(seconds.get(key,0) for key in done if key not in progress.get('reused',[]))
    if stage!='verify':
        past+=progress.get('input_check_s',0)
    current=max(0,elapsed-past)
    low=mid=high=0
    for key in STAGES:
        if key in done or key=='subject' and item['flight']!='lt074':
            continue
        cost=expected[key]
        lo,hi=cost*.65,cost*1.8
        if key=='map':
            lo,hi=map_low,map_high
        if key==stage:
            total=work.get('total',0)
            count=work.get('count',0)
            if key=='match' and total and work.get('blockSeconds'):
                duration=work['blockSeconds']
                remaining=max(0,(total-count)*duration-max(0,current-25-count*duration))
                cost=remaining+20
                lo,hi=cost*.75,cost*1.4
            elif total and 0<count<=total and key in ('features','stereo','map'):
                fraction=count/total
                # Mapping has a final global adjustment after the last image is registered.
                if key=='map':
                    fraction*=.84
                measured=current/fraction if current>0 else cost
                weight=min(.85,fraction*1.5)
                cost=max(0,(cost*(1-weight)+measured*weight)*(1-fraction))
                lo,hi=cost*.65,cost*1.8
            else:
                cost=max(cost*.15,cost-current)
                lo=max(lo*.1,lo-current)
                hi=max(hi*.2,hi-current)
        low+=min(lo,cost)
        mid+=cost
        high+=max(hi,cost)
    return dict(percent=min(99,math.floor(100*elapsed/max(1,elapsed+mid))),
                seconds=round(mid),low=round(low),high=round(high))
