"""Final version acceptance: keep V10.86 failed evidence separate and linked."""
import csv
import json
import hashlib
from datetime import datetime
from build_pid_deadband_v1087_20261202 import R,DAY,OUT


def main():
    path=sorted(DAY.glob('板上复测_*.json'))[-1]
    q=json.loads(path.read_text('utf8'))
    groups={name:[c for c in q['cases'] if marker in c['label']] for name,marker in (
        ('positive_fraction_N0','positive fractional N0'),('negative_cancel','negative cancellation'),
        ('Z0_cancel','deadband cancellation'),('running','V1087 actual start Z0 hold and minimumRUN'))}
    assert q['passed'] and q['restored'],q.get('error')
    assert [len(groups[k]) for k in groups]==[5,5,5,1]
    assert all(c['passed'] for group in groups.values() for c in group)
    edges=[];streams={};fourway_faults=[]
    for name in ('330','316_WJ1','316_WJ2'):
        file=DAY/(path.stem+'_'+name+'.jsonl')
        prev=None;count=0;first=None
        for line in file.open(encoding='utf8'):
            z=json.loads(line);count+=1
            if first is None:first=z['at']
            if z['unit']:
                if any(z['gpio'][4:6]):fourway_faults.append(dict(at=z['at'],unit=z['unit'],gpio=z['gpio']))
                if prev is not None:
                    for ch,(a,b) in enumerate(zip(prev['gpio'],z['gpio'])):
                        if a!=b:edges.append(dict(at=z['at'],previous_at=prev['at'],t=z['t'],unit=z['unit'],channel=ch,
                            output='Y'+str(ch).zfill(2),before=a,after=b,sample_interval_s=z['t']-prev['t']))
            prev=z
        streams[name]=dict(unit=z['unit'],samples=count,start=first,end=z['at'])
    assert not fourway_faults,fourway_faults
    edges.sort(key=lambda e:e['t'])
    starts=[e for e in edges if e['channel']<2 and e['after']==1]
    assert len(starts)==1,starts
    start=starts[0]
    stop=next(e for e in edges if e['unit']==start['unit'] and e['channel']==start['channel'] and e['after']==0 and e['t']>start['t'])
    run_seconds=stop['t']-start['t']
    assert run_seconds>=180,run_seconds
    with (DAY/'全部外机DO跳变时序.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        fields=['at','previous_at','unit','output','before','after','sample_interval_s']
        writer=csv.DictWriter(stream,fieldnames=fields,extrasaction='ignore');writer.writeheader();writer.writerows(edges)
    result=dict(passed=True,report=path.name,restored=q['restored'],group_counts={k:len(v) for k,v in groups.items()},
        streams=streams,actual_start=start,actual_stop=stop,actual_run_seconds=run_seconds,
        duration_uncertainty_s=start['sample_interval_s']+stop['sample_interval_s'],fourway_outputs_remained_off=True,
        old_failure_evidence='测试证据/PID零需求板测_V1086_20261202/板上复测_1796174001014759200.json',
        physical_scope='GPIO latches / software feedback; physical room NTC, simulated316 ADC pressure, isolated loads')
    (DAY/'板测独立验收.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    import audit_pid_feedback_20261202 as audit
    audit.DAY=DAY;audit.main()
    audit_result=json.loads((DAY/'反馈与GPIO独立核对.json').read_text('utf8'))
    assert all(not r.get('isolated_actual_count_mismatches') and not r.get('configured_unit_communication_errors') for r in audit_result)
    mpath=OUT/'PRODUCTION/manifest.json';m=json.loads(mpath.read_text('utf8'))
    m.update(hardware_tested=True,hardware_test_scope='5 N0 fractional,5 negative cancellation,5 Z0 cancellation,actual startup/running-Z0/minimum180s unload; GPIO-only relay bench')
    mpath.write_text(json.dumps(m,ensure_ascii=False,indent=2),'utf8')
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
