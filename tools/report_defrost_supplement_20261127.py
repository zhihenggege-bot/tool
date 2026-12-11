"""Independent streaming review of every recorded GPIO/AO edge and defrost cycle."""
import argparse
import csv
import json
from pathlib import Path
from board_defrost_supplement_20261127 import DAY

LABELS=['Y00压机1','Y01压机2','Y02风机1/低速','Y03风机2','Y04四通阀1','Y05四通阀2','Y06底盘加热','Y07风机高速']


def analyze(path):
    edges=[];cycles=[];prev=None;cycle=None;count=0;maxgap=0;maxinput=0;fault_edges=[]
    with path.open(encoding='utf8') as stream:
        for line in stream:
            try:z=json.loads(line)
            except json.JSONDecodeError:break  # Live review may encounter the last partial line.
            count+=1;maxinput=max(maxinput,z['input_gap_s']);s=z['symbols'];state=s['PSC316DefrostState'][0]
            if cycles and 'idle' in cycles[-1] and 'idle_next' not in cycles[-1]:
                prior=cycles[-1];prior['idle_next']=z
                rt=prior['last_recovery']['symbols']['PSC316DefrostRecoveryTick']
                prior['recovery_exit_elapsed_bracket_ms']=[prior['last_recovery']['tick']-rt,z['tick']-rt]
                prior['recovery_60s_boundary_consistent']=prior['last_recovery']['tick']-rt<60000<=z['tick']-rt
            if prev:
                maxgap=max(maxgap,z['t']-prev['t'])
                for i,(a,b) in enumerate(zip(prev['gpio'],z['gpio'])):
                    if a!=b:edges.append(dict(station=z['station'],signal=LABELS[i],before=a,after=b,
                        previous_at=prev['at'],at=z['at'],t=z['t'],tick=z['tick'],
                        interval_lo_t=prev['t'],interval_hi_t=z['t'],state=state,phase=z['published'][:2],
                        runtime=s['PSC316DefrostRunTime'],fin=z['published'][11:13],faults=z['faults']))
                if z['AO']!=prev['AO']:edges.append(dict(station=z['station'],signal='AO0/AO1',before=prev['AO'],after=z['AO'],
                    previous_at=prev['at'],at=z['at'],t=z['t'],tick=z['tick'],interval_lo_t=prev['t'],interval_hi_t=z['t'],state=state))
                if z['faults']!=prev['faults']:fault_edges.append(dict(at=z['at'],faults=z['faults']))
            if state==1 and (not prev or prev['symbols']['PSC316DefrostState'][0]!=1):
                cycle=dict(station=z['station'],entry=z,entry_previous=prev,observed_phase_sequence=[1],
                    max_runtime=[0,0],active_output_violation_samples=[],recovery_output_violation_samples=[],recovery_transition_samples=[],active_entry_transition_samples=[])
                cycles.append(cycle)
            if cycle:
                if state in (1,2):
                    cycle['max_runtime']=[max(a,b) for a,b in zip(cycle['max_runtime'],s['PSC316DefrostRunTime'])]
                if state==1:
                    cycle['last_active']=z
                    if any(z['gpio'][i] for i in (2,3,4,5,7)) or any(z['AO']):
                        row=dict(at=z['at'],gpio=z['gpio'],AO=z['AO'])
                        if z['t']==cycle['entry']['t']:cycle['active_entry_transition_samples'].append(row)
                        else:cycle['active_output_violation_samples'].append(row)
                if state==2:
                    if 'recovery_entry' not in cycle:
                        cycle['recovery_entry']=z;cycle['observed_phase_sequence'].append(2)
                    cycle['last_recovery']=z
                    if any(z['gpio'][i] for i in (0,1,2,3,4,5,7)) or any(z['AO']):
                        row=dict(at=z['at'],gpio=z['gpio'],AO=z['AO'],sample_tick=z['tick'],recovery_tick=s['PSC316DefrostRecoveryTick'])
                        if s['PSC316DefrostRecoveryTiming'][0] and z['tick']<s['PSC316DefrostRecoveryTick']:
                            row['reason']='GPIO/tick read preceded recovery-start timestamp read later in the same non-atomic sample'
                            cycle['recovery_transition_samples'].append(row)
                        else:cycle['recovery_output_violation_samples'].append(row)
                if state==0:
                    cycle['idle']=z;cycle['observed_phase_sequence'].append(0)
                    rec=cycle.get('last_recovery')
                    if rec:
                        rt=rec['symbols']['PSC316DefrostRecoveryTick']
                        cycle['recovery_elapsed_at_idle_ms']=z['tick']-rt
                        cycle['recovery_elapsed_at_previous_ms']=rec['tick']-rt
                        cycle['full60s_recovery_passed']=z['tick']-rt>=60000 and rec['tick']-rt<60300
                    entry=cycle['entry'];timed=entry['symbols']['PSC316DefrostTimedMode'][0]
                    ambient=entry['published'][2];settings=entry['settings']
                    expected=(settings[19]-(ambient>60))*60 if timed else settings[26 if ambient>0 else 27]*60
                    cycle.update(timed_mode=bool(timed),expected_duration_s=expected,
                        cycle_edges=[e for e in edges if entry['t']-.3<=e['t']<=z['t'] and e['signal'] in LABELS],
                        active_outputs_passed=not cycle['active_output_violation_samples'],
                        recovery_outputs_passed=not cycle['recovery_output_violation_samples'])
                    cycle=None
            prev=z
    return dict(file=path.name,samples=count,max_sample_gap_s=maxgap,max_input_refresh_gap_s=maxinput,
        cycles=cycles,edges=edges,fault_edges=fault_edges,last=prev)


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--attempt',default='1');args=ap.parse_args()
    folder=DAY if args.attempt=='1' else DAY.with_name(DAY.name+'_第'+args.attempt+'轮')
    result=json.loads((folder/'补测结果.json').read_text('utf8'))
    boards=[analyze(p) for p in sorted(folder.glob('316*_原始采样.jsonl'))]
    q=dict(scope='Independent raw-stream analysis; terminal voltage/contacts/mechanical valve position not measured',
        driver_sequence_completed=result.get('sequence_completed',False),restored=result.get('restored',False),boards=boards,
        pending='Each duration/temperature stimulus and edge must be compared with marks; completed driver is not acceptance')
    (folder/'独立输出时序核对.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    with (folder/'全部DO及AO变化.csv').open('w',encoding='utf-8-sig',newline='') as f:
        fields=['station','signal','before','after','previous_at','at','interval_lo_t','interval_hi_t','state']
        w=csv.DictWriter(f,fields,extrasaction='ignore');w.writeheader()
        for b in boards:w.writerows(b['edges'])
    print(json.dumps(dict(completed=q['driver_sequence_completed'],restored=q['restored'],boards=[dict(file=b['file'],samples=b['samples'],gap=b['max_sample_gap_s'],
        cycles=[dict(sequence=c['observed_phase_sequence'],expected=c.get('expected_duration_s'),runtime=c['max_runtime'],recovery=c.get('recovery_elapsed_at_idle_ms'),
            active_violations=len(c['active_output_violation_samples']),recovery_violations=len(c['recovery_output_violation_samples'])) for c in b['cycles']]) for b in boards])))


if __name__=='__main__':main()
