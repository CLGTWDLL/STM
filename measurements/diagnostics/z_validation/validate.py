"""Automate telemetry validation, native fault injection and causal I-Z replay.
No motion backend. With --observe the only board commands are PING and SET_STREAM.
Run on the local project H2 only when idle, disconnected from other control software.
"""
from pathlib import Path
from datetime import datetime
import argparse, hashlib, json, sys
import numpy as np
from engine_check import run as engine_check
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/'atomic_check'))
sys.path.insert(0,str(ROOT.parent/'iz_check'))
from replay import replay as replay_frames
from check_iz import search, DATA

def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def baseline(folder):
    audit=replay_frames(folder)
    # Accept N+1 points only if the time stamps prove that both endpoints
    # belong to the intended window, with one trailing packet during stream off.
    v=np.loadtxt(folder/'current.csv',delimiter=',',skiprows=1)
    if not audit['ok']:
        if audit['errors']!=['unexpected extra RX'] or len(v)!=1456 or audit['telemetry']!=len(v)+1:
            raise ValueError(audit['errors'])
        tail=audit['rx_only_tail_ms'][0]
        if not (v[-1,1]-v[0,1]<=15000<tail-v[0,1] and 9<=tail-v[-1,1]<=12):
            raise ValueError('unexpected timing')
    if (len(v)<1454 or not np.isfinite(v).all() or not (v[:,2:9]==[30768,30773,40000,32440,24817,3,0]).all()
        or np.max(np.abs(v[:,11:13]))>=2.0 or np.any(v[:,14]!=1)):
        raise ValueError('invalid baseline or changed instrument')
    info=dict(folder=folder.name,frames=len(v),first_ms=int(v[0,1]),last_ms=int(v[-1,1]),
              sha256_rx=digest(folder/'rx.bin'),replay_report=audit,exclude_first_for_statistics=10)
    for index,label in [(11,'raw'),(12,'filtered')]:
        x=v[10:,index]*1000
        info[label]=dict(median_pA=float(np.median(x)),sd_pA=float(np.std(x)),negative_share=float(np.mean(x<0)),
                         peak_abs_all_pA=1000*float(np.max(np.abs(v[:,index]))))
    # This is a time-only control, never a candidate displacement sweep.
    info['time_only_windows']=search(v[10::5,0],v[10::5,12],5)
    return info

def replay_iz(x,y):
    """Streaming experiment on recorded points. Test the newest sample first.
    No fitting beyond a stop point. Candidate stops the run, not a target code.
    """
    if len(x)!=len(y) or len(x)==0:raise ValueError('empty or unpaired record')
    windows=[10,15,20,30]
    direction=0;step=None
    def event(k,reason,detail=None):
        return dict(consumed=k+1,reason=reason,observed_code=int(x[k]) if np.isfinite(x[k]) else None,
                    observed_nA=float(y[k]) if np.isfinite(y[k]) else None,
                    observation=detail,command_sent=False)
    for k,(code,current) in enumerate(zip(x,y)):
        if not np.isfinite([code,current]).all() or code<0 or code>65535 or code!=int(code):
            return event(k,'invalid_sample')
        if abs(current)>=2.0:return event(k,'current_stop')
        if k==0:continue
        delta=code-x[k-1]
        if step is None:step=delta
        if delta==0 or step!=delta:return event(k,'missing_or_reversed_step')
        direction=1 if delta>0 else -1
        for n in windows:
            if k+1<n:continue
            # Treat increasing current during a recorded approach as a candidate.
            # No sign is assumed for the physical direction of the piezo.
            span=slice(k+1-n,k+1)
            r=search(direction*x[span],y[span],n)
            if r['strict_count']:
                hit=r['best_strict']
                hit['start']*=direction;hit['end']*=direction
                hit['n']=n
                return event(k,'candidate_stop_needs_independent_repeat',hit)
    return event(len(x)-1,'end_no_candidate')

def run(acquire=False):
    if acquire:
        import observe
        observe.HERE=ROOT
        folder=observe.capture(97,15)
    else:
        folder=sorted((ROOT/'runs').glob('fixed_*'))[-1]
    fixed=baseline(folder)
    firmware=engine_check()
    trials=[]
    for p in sorted(DATA.glob('IZ_20261228_*.csv')):
        a=np.loadtxt(p,skiprows=1,delimiter=',')
        result=replay_iz(a[:,0],a[:,2])
        result.update(source=p.name,sha256=digest(p),rows=len(a))
        trials.append(result)
    # Separate records can have changed motor position, bias or geometry.
    # Never match them by code alone or label any isolated candidate confirmed.
    native_fail=[q['case'] for q in firmware['tests'] if not q['restored']]
    out=dict(created=datetime.now().astimezone().isoformat(),telemetry=fixed,
             recorded_sweeps=trials,limit_nA=2,software_only=True,
             stock_no_origin_return=native_fail,model_checks=len(firmware['proposed']),
             verified_displacement=False,physical_gap='not visible; sample present',
             state='no_live_motion',commands_to_move=0,confirmed_intervals=[],
             restrictions=['No independent gap or Z readback','Only PC mock implements the proposed return logic',
             'Consecutive historical CSV files cannot attest unchanged motor position or setup'])
    (ROOT/'validation.json').write_text(json.dumps(out,ensure_ascii=False,allow_nan=False,indent=2),'utf8')
    print('Idle baseline',fixed['folder'],fixed['frames'],fixed['filtered'])
    print('Unmodified engine cases without origin return:',native_fail)
    print('PC-only proposal cases:',len(firmware['proposed']))
    for r in trials:print(r['source'],r['reason'],r['consumed'],r['observed_nA'])
    print(out['state'],'motion commands:',out['commands_to_move'])
    return out
if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--observe',action='store_true',help='Also record 15 s idle H2 telemetry. Default is offline.')
    run(parser.parse_args().observe)
