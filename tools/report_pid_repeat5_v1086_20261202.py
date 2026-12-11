"""Aggregate repetitions without treating a defect reproduction as acceptance."""
import csv
import json
from pathlib import Path
from datetime import datetime

ROOT=Path(__file__).resolve().parents[1]
DAY=ROOT/'测试证据/PID零需求板测_V1086_20261202'
NAMES=['压机1','压机2','风机1','风机2','四通阀1','四通阀2','曲轴加热','高档输出']


def main():
    fractions=[];cancellations=[];cycles=[];investigations=[];traces=[];all_edges=[]
    for path in sorted(DAY.glob('板上复测_*.json')):
        q=json.loads(path.read_text('utf8'))
        defect=q.get('purpose')=='investigate_Z0_pending_start'
        if defect:investigations.append(dict(file=path.name,defect_reproduced=q.get('defect_reproduced'),
            acceptance_passed=q.get('acceptance_passed'),test_execution_passed=q.get('test_execution_passed')))
        for case in q['cases']:
            label=case['label']
            if 'positive fractional' in label and not defect:
                fractions.append(dict(label=label,passed=case.get('passed'),private=case.get('private'),source=path.name))
            if 'pending cancellation' in label and not defect:
                cancellations.append(dict(label=label,passed=case.get('passed'),source=path.name))
            if ('positive load plus minimum-run unload' in label or (label.startswith('real cycle') and 'observed_seconds' in case)) and not defect:
                cycles.append(dict(label=label,passed=case['passed'],unit=case['unit'],compressor=case.get('compressor',case.get('channel')),
                    observed_seconds=case['observed_seconds'],start=case['start']['at'],stop=case['stop']['at'],source=path.name))
        for name in ('330','316_WJ1','316_WJ2'):
            raw=DAY/(path.stem+'_'+name+'.jsonl')
            before=None;first=None;last=None;count=0
            with raw.open(encoding='utf8') as stream:
                for line in stream:
                    row=json.loads(line);count+=1
                    if first is None:first=row['at']
                    last=row['at']
                    if row['unit'] and before is not None:
                        for ch,(old,new) in enumerate(zip(before['gpio'],row['gpio'])):
                            if old!=new:all_edges.append(dict(at=row['at'],t=row['t'],previous_at=before['at'],unit=row['unit'],
                                output='Y'+str(ch).zfill(2),name=NAMES[ch],before=old,after=new,
                                sample_interval_s=row['t']-before['t'],scope='defect investigation' if defect else 'acceptance',file=raw.name))
                    before=row
            traces.append(dict(file=raw.name,samples=count,start=first,end=last))
    all_edges.sort(key=lambda e:e['t'])
    for cycle in cycles:
        group=cycle['source'].removesuffix('.json')+'_'
        channel='Y'+str(cycle['compressor']-1).zfill(2)
        estimate=datetime.fromisoformat(cycle['start']).timestamp()
        candidates=[e for e in all_edges if e['file'].startswith(group) and
                    e['unit']==int(cycle['unit']) and e['output']==channel and e['after']==1 and
                    abs(datetime.fromisoformat(e['at']).timestamp()-estimate)<3]
        assert len(candidates)==1,(cycle,candidates)
        start=candidates[0]
        stop=next(e for e in all_edges if e['file'].startswith(group) and e['unit']==start['unit'] and
                  e['output']==channel and e['after']==0 and e['t']>start['t'])
        fans=[e for e in all_edges if e['file'].startswith(group) and e['unit']==start['unit'] and
              e['output'] in ('Y02','Y03')]
        fan_on=next((e for e in reversed(fans) if e['after']==1 and e['t']<=start['t']),None)
        fan_off=next((e for e in fans if e['after']==0 and e['t']>=stop['t']),None)
        cycle.update(GPIO_start=start['at'],GPIO_stop=stop['at'],GPIO_run_seconds=stop['t']-start['t'],
                     GPIO_duration_uncertainty_seconds=start['sample_interval_s']+stop['sample_interval_s'],
                     fan_on=fan_on['at'] if fan_on else None,fan_off=fan_off['at'] if fan_off else None,
                     fan_lead_seconds=start['t']-fan_on['t'] if fan_on else None,
                     fan_after_stop_seconds=fan_off['t']-stop['t'] if fan_off else None)
    with (DAY/'全部重复轮次_外机DO时序.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        fields=['at','previous_at','unit','output','name','before','after','sample_interval_s','scope','file']
        w=csv.DictWriter(stream,fieldnames=fields,extrasaction='ignore');w.writeheader();w.writerows(all_edges)
    result=dict(fraction_cases=fractions,pending_cancellations=cancellations,actual_cycles=cycles,
                defect_investigations=investigations,traces=traces,
                original_fix_cases_passed=len(fractions)>=5 and len(cancellations)>=5 and len(cycles)>=5 and
                    all(c['passed'] for c in fractions+cancellations+cycles),
                overall_acceptance_passed=False if any(i.get('defect_reproduced') for i in investigations) else None,
                physical_contacts_or_voltage_verified=False)
    (DAY/'重复测试汇总.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    print('fraction',len(fractions),'cancellations',len(cancellations),'actual cycles',len(cycles),
          'original fix cases passed',result['original_fix_cases_passed'],'defect investigations',investigations)
    print(json.dumps(cycles,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
