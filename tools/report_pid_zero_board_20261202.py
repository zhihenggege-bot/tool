"""Derive actual DO/command timing from retained independent probe streams."""
import csv
import json
import hashlib
from pathlib import Path
from datetime import datetime

ROOT=Path(__file__).resolve().parents[1]
DAY=ROOT/'测试证据/PID零需求板测_V1086_20261202'
NAMES=['压机1','压机2','风机1','风机2','四通阀1','四通阀2','曲轴加热','高档输出']


def main():
    # The main full-start/minimum-run regression precedes any narrow
    # fractional-delta supplement. Keep the reports distinct.
    report=sorted(DAY.glob('板上复测_*.json'))[0]
    q=json.loads(report.read_text('utf8'))
    stem=report.stem
    allrows=[];edges=[];commands=[];ranges={};errors=[]
    for name in ('330','316_WJ1','316_WJ2'):
        path=DAY/(stem+'_'+name+'.jsonl')
        rows=[json.loads(line) for line in path.open(encoding='utf8')]
        unit=rows[0]['unit'];ranges[name]=dict(unit=unit,samples=len(rows),start=rows[0]['at'],end=rows[-1]['at'])
        before=None
        for z in rows:
            allrows.append(z)
            if unit==0:
                signature=(z['requests'],z['parameters']['880'],z['parameters']['881'])
                if before is None or signature!=(before['requests'],before['parameters']['880'],before['parameters']['881']):
                    commands.append(dict(at=z['at'],t=z['t'],requests=z['requests'],N=z['parameters']['880'],
                        target=z['parameters']['881'],room=z['parameters']['738'],setpoint=z['parameters']['739']))
            elif before is not None:
                for ch,(old,new) in enumerate(zip(before['gpio'],z['gpio'])):
                    if old!=new:
                        edges.append(dict(at=z['at'],previous_at=before['at'],t=z['t'],unit=unit,channel=ch,
                            output='Y'+str(ch).zfill(2),name=NAMES[ch],before=old,after=new,
                            sample_interval_s=z['t']-before['t']))
            before=z
    edges.sort(key=lambda z:z['t']);commands.sort(key=lambda z:z['t'])
    with (DAY/'外机全部DO跳变时序.csv').open('w',encoding='utf-8-sig',newline='') as f:
        columns=['at','previous_at','unit','output','name','before','after','sample_interval_s']
        w=csv.DictWriter(f,fieldnames=columns,extrasaction='ignore');w.writeheader();w.writerows(edges)
    with (DAY/'330需求和请求变化.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['at','requests','N','target','room','setpoint'],extrasaction='ignore')
        w.writeheader();w.writerows(commands)
    # Count only GPIO starts; direction0->1. Cancelled preparations may start
    # fans, and that intentional stimulus must not be labelled spontaneous.
    starts=[z for z in edges if z['channel']<2 and z['after']==1]
    durations=[]
    for e in starts:
        stop=next((z for z in edges if z['t']>e['t'] and z['unit']==e['unit'] and z['channel']==e['channel'] and z['after']==0),None)
        durations.append(dict(unit=e['unit'],compressor=e['channel']+1,start=e['at'],stop=stop['at'] if stop else None,
            observed_seconds=stop['t']-e['t'] if stop else None,
            uncertainty_seconds=e['sample_interval_s']+(stop['sample_interval_s'] if stop else 0)))
    result=dict(report=report.name,passed=q['passed'],restored=q['restored'],errors=q.get('error'),
        streams=ranges,DO_edges=edges,compressor_durations=durations,commands=commands,
        source_note='Independent per-probe JSONL are primary evidence; initial merged observer JSONL was empty due wrapper omission.',
        hardware_scope='GPIO latch readback, software demand and EEV position; no physical contact/voltage verification')
    (DAY/'独立时序验收.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    (DAY/'证据SHA256.json').write_text(json.dumps({p.relative_to(DAY).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
        for p in DAY.rglob('*') if p.is_file() and p.name!='证据SHA256.json'},ensure_ascii=False,indent=2),'utf8')
    print(json.dumps(dict(passed=result['passed'],restored=result['restored'],streams=ranges,durations=durations),ensure_ascii=False,indent=2))


if __name__=='__main__':main()
