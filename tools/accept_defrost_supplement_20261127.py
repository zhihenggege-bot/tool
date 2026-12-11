"""Case-level acceptance separate from the driver completion flag."""
import json
import argparse
from pathlib import Path
from board_defrost_supplement_20261127 import DAY
from report_defrost_supplement_20261127 import analyze


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--partial',action='store_true');args=ap.parse_args()
    folder=DAY.with_name(DAY.name+'_第2轮')
    r=json.loads((folder/'补测结果.json').read_text('utf8'))
    timed_folder=DAY.with_name(DAY.name+'_第3轮')
    continuation=json.loads((timed_folder/'补测结果.json').read_text('utf8'))
    marks={x['label']:x for q in (r,continuation) for x in q['marks']}
    boards=[analyze(p) for sub in (folder,timed_folder) for p in sub.glob('316*_原始采样.jsonl')]
    by_unit={}
    for b in boards:
        u=b['last']['station']
        if u not in by_unit:by_unit[u]=b
        else:by_unit[u]['cycles'].extend(b['cycles'])
    checks=[];notes=[dict(name='Recorded PC logging interruption',error=r.get('error'),
        handling='Second run completed manual/normal-auto stages and restored;third run resumes only timed fallback. First/second original failures are preserved.')]
    def ck(name,actual,expected=True):
        checks.append(dict(name=name,actual=actual,expected=expected,passed=actual==expected))
    def point(label,u):return marks[label]['outdoor'][str(u)]
    def cycle_for(label,u):
        t=point(label,u)['t']
        return next(c for c in by_unit[u]['cycles'] if c['entry']['t']-.5<=t<=c.get('idle',c.get('last_recovery',c['last_active']))['t']+.5)
    ck('normal-auto stages completed before PC interruption','auto round2 heat reload' in marks)
    ck('timed continuation completed',continuation.get('sequence_completed',False))
    ck('both runs restored original settings and real inputs',r.get('restored',False) and continuation.get('restored',False))
    ck('no timed continuation execution error',bool(continuation.get('error')),False)
    ck('no cleanup error',bool(r.get('cleanup_error')),False)
    ck('no timed continuation cleanup error',bool(continuation.get('cleanup_error')),False)
    ck('baseline stations retained',sorted(by_unit),[1,4])
    # Entry and ongoing outputs are checked from all raw samples, not one mark.
    for u,b in by_unit.items():
        for i,c in enumerate(b['cycles']):
            ck(f'unit{u} cycle{i+1} complete lifecycle',c['observed_phase_sequence'],[1,2,0])
            ck(f'unit{u} cycle{i+1} active fan/coils/AO off',not c['active_output_violation_samples'])
            ck(f'unit{u} cycle{i+1} recovery outputs off',not c['recovery_output_violation_samples'])
            ck(f'unit{u} cycle{i+1} 60s recovery bracket consistent',c.get('recovery_60s_boundary_consistent',False))
            if c.get('active_entry_transition_samples') or c.get('recovery_transition_samples'):
                notes.append(dict(name=f'unit{u} cycle{i+1} non-atomic transition samples',
                    entry=c.get('active_entry_transition_samples'),recovery=c.get('recovery_transition_samples'),
                    limitation='First state transition sample is not atomic with GPIO read; raw previous/next samples retained for review'))
    # Manual one-loaded/one-idle partner preparation, ordinary protections active.
    c=cycle_for('manual unit1 active',1);entry=c['entry'];initial=entry['gpio'][:2]
    ck('manual partner precondition exactly one running',sum(initial),1)
    partner=initial.index(0);edge=next(e for e in c['cycle_edges'] if e['signal'].startswith('Y0'+str(partner)) and e['after']==1)
    lo=edge['interval_lo_t']-entry['t'];hi=edge['interval_hi_t']-c['entry_previous']['t']
    notes.append(dict(name='manual partner30s',observed_interval_s=[lo,hi],criterion='User previously accepted >=29.4s for nominal30s compressor stagger; strict60s recovery evaluated separately'))
    ck('manual partner30s output window',lo>=29.4 and hi<33)
    for label,fin,gpio in [('end30C below threshold',[299,100],[1,1]),('end30C first circuit off only',[300,100],[0,1]),
        ('end60C below threshold',[300,599],[0,1]),('end60C recovery entered',[300,600],[0,0])]:
        p=point(label,4);ck(label+' actual published fin',p['published'][11:13],fin);ck(label+' actual GPIO',p['gpio'][:2],gpio)
    ck('changed60C setting reached316',point('end60C setting reached316',4)['settings'][25],600)
    ck('fin30s interruption reset observed',point('auto fin hold resets at equality',1)['symbols']['FinLowCount'][0],0)
    for rn,minutes in ((1,{1:2,4:3}),(2,{1:4,4:2})):
        for u,m in minutes.items():
            label=f'auto{rn} unit{u} entered';c=cycle_for(label,u);e=c['entry'];s=e['settings']
            ck(f'auto{rn}/unit{u} normal mode',e['symbols']['PSC316DefrostTimedMode'][0],0)
            ck(f'auto{rn}/unit{u} configured duration',s[26 if u==1 else 27],m)
            ck(f'auto{rn}/unit{u} minute counter reached',c['max_runtime'],[m*60,m*60])
            ck(f'auto{rn}/unit{u} ambient qualifier',e['symbols']['NormalEnvLowCount'][0],60)
            ck(f'auto{rn}/unit{u} actual fin qualifier',any(x>=30 for x in e['symbols']['FinLowCount'][:2]))
            ck(f'auto{rn}/unit{u} actual minimum run',max(c['entry_previous']['symbols']['CompRunTime'][:2])>=s[20]*60)
            # Compare elapsed phase window as evidence; second-pulse counters may
            # expire <exact wall minutes. Do not silently grant full-ms acceptance.
            end=c['recovery_entry'];last=c['last_active'];prev=c['entry_previous']
            bound=[last['t']-e['t'],end['t']-prev['t']]
            notes.append(dict(name=f'auto{rn}/unit{u} real active phase',expected_s=m*60,observed_interval_s=bound,
                strict_full_seconds_confirmed=bound[0]>=m*60,
                definitively_short_of_full_seconds=bound[1]<m*60))
            for comp in (0,1):
                edge=next(e for e in c['cycle_edges'] if e['signal'].startswith('Y0'+str(comp)) and e['after']==0)
                do_bound=[edge['interval_lo_t']-e['t'],edge['interval_hi_t']-prev['t']]
                notes.append(dict(name=f'auto{rn}/unit{u}/compressor{comp+1} GPIO defrost interval',
                    expected_s=m*60,observed_interval_s=do_bound,strict_full_seconds_confirmed=do_bound[0]>=m*60,
                    definitively_short_of_full_seconds=do_bound[1]<m*60))
    for ix,seconds in ((1,60),(2,180)):
        label=f'timed{ix} natural active'
        if args.partial and label not in marks:
            notes.append(dict(name=label,status='pending, not executed yet'));continue
        c=cycle_for(label,1);e=c['entry']
        ck(f'timed{ix} timed mode selected',e['symbols']['PSC316DefrostTimedMode'][0],1)
        ck(f'timed{ix} failed circuit remains off',e['gpio'][0],0)
        ck(f'timed{ix} healthy circuit runs',e['gpio'][1],1)
        ck(f'timed{ix} unavailable circuit published6',e['published'][0],6)
        ck(f'timed{ix} healthy counter reaches required duration',c['max_runtime'][1],seconds)
        ck(f'timed{ix} equality inhibits',point(f'timed{ix} threshold equality inhibits',1)['symbols']['PSC316DefrostState'][0],0)
        ck(f'timed{ix} above inhibits',point(f'timed{ix} above threshold inhibits',1)['symbols']['PSC316DefrostState'][0],0)
        end=c['recovery_entry'];prev=c['entry_previous']
        edge=next(x for x in c['cycle_edges'] if x['signal'].startswith('Y01') and x['after']==0)
        bound=[edge['interval_lo_t']-e['t'],edge['interval_hi_t']-prev['t']]
        notes.append(dict(name=f'timed{ix}/unit1/compressor2 GPIO defrost interval',expected_s=seconds,
            observed_interval_s=bound,strict_full_seconds_confirmed=bound[0]>=seconds,
            definitively_short_of_full_seconds=bound[1]<seconds))
    spans=sorted((c['entry']['t'],c.get('idle',c['last_recovery'])['t'],u) for u,b in by_unit.items() for c in b['cycles'])
    overlaps=[(a,b) for a,b in zip(spans,spans[1:]) if b[0]<a[1] and a[2]!=b[2]]
    ck('cross-machine active/recovery mutually exclusive',overlaps,[])
    # Verify each source file still matches the bound initial inventory.
    from build_normal_poll_v1082_20261126 import inventory
    ck('firmware source remained unchanged',inventory()==r['source_before'])
    strict_short=[n for n in notes if 'GPIO defrost interval' in n.get('name','') and n.get('definitively_short_of_full_seconds')]
    q=dict(checks=checks,notes=notes,functional_checks_passed=all(c['passed'] for c in checks),
        strict_defrost_duration_accepted=not strict_short,strict_duration_short_evidence=strict_short,
        manual_normal_modbus_interface_accepted=False,
        passed=False,
        limitation='Passing functional/counter checks does not close strict real-second timing, all parameter combinations, real sensor/terminal/mechanical measurements or unresolved0/4/6C specification boundaries')
    (folder/('阶段核对_未完成.json' if args.partial else '逐项验收.json')).write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print('ACCEPTANCE',len(checks),'FAILURES',[x for x in checks if not x['passed']])
    print('REAL SECOND REVIEW',notes)


if __name__=='__main__':main()
