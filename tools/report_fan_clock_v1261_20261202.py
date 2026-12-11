"""Independent GPIO-edge and64-bit stamp audit of the completed board run."""
import csv
import json
from collections import defaultdict
from build_fan_clock_v1261_20261202 import R,OUT,DAY
from build_normal_stop_v1070_20261119 import inventory


def main():
    paths=sorted(DAY.glob('板测_*.json'))
    path=next(p for p in reversed(paths) if json.loads(p.read_text('utf8')).get('passed'))
    q=json.loads(path.read_text('utf8'))
    assert len(q['cases'])==4 and q['restored']
    dep=json.loads((DAY/'烧录记录.json').read_text('utf8'));assert dep['passed']
    runs={};stops={};last_action={};seenrun={};seenstop={}
    on=[];off=[];actions=[];previous=None;samples=0;maxgap=0
    for line in path.with_suffix('.jsonl').open(encoding='utf8'):
        z=json.loads(line);samples+=1
        assert z['indoor']['p']['1300']==z['indoor']['p']['1299']==0,z
        if previous:maxgap=max(maxgap,z['t']-previous['t'])
        if previous is None:
            # Runtime stamps survive ordinary stopped test attempts. Seed the
            # baseline so earlier runs are preserved, not counted again here.
            for u,v in z['outdoor'].items():
                if v['OutdoorFanChangeTickValid'][0]:last_action[u]=v['OutdoorFanChangeTick'][0]
                for ch in (0,1):
                    key=(u,ch)
                    if v['OutdoorFanRunTickValid'][ch]:seenrun[key]=v['OutdoorFanRunTick'][ch]
                    if v['OutdoorFanStopTickValid'][ch]:
                        seenstop[key]=v['OutdoorFanStopTick'][ch];stops[key]=v['OutdoorFanStopTick'][ch]
        for u,v in z['outdoor'].items():
            assert not any(v['gpio'][0:2]+v['gpio'][4:6]),('compressor/fourway toggled',z)
            action=v['OutdoorFanChangeTick'][0]
            if v['OutdoorFanChangeTickValid'][0] and action!=last_action.get(u):
                if u in last_action:
                    elapsed=action-last_action[u]
                    assert elapsed>=15000,('fan action interval too short',u,elapsed,z)
                    actions.append(dict(unit=u,at=z['at'],interval_ms=elapsed))
                last_action[u]=action
            for ch in (0,1):
                key=(u,ch);rt=v['OutdoorFanRunTick'][ch];st=v['OutdoorFanStopTick'][ch]
                if v['OutdoorFanRunTickValid'][ch] and rt!=seenrun.get(key):
                    seenrun[key]=rt;runs[key]=rt
                    row=dict(unit=u,fan=ch+1,at=z['at'],tick_ms=rt)
                    if key in stops:
                        row['off_to_restart_ms']=rt-stops[key]
                        assert row['off_to_restart_ms']>=30000,('minimum stop violated',row)
                    on.append(row)
                if v['OutdoorFanStopTickValid'][ch] and st!=seenstop.get(key):
                    seenstop[key]=st;stops[key]=st
                    row=dict(unit=u,fan=ch+1,at=z['at'],tick_ms=st,run_ms=st-runs[key])
                    assert row['run_ms']>=30000,('minimum run violated',row)
                    off.append(row)
        previous=z
    assert len(on)==len(off)==8,(len(on),len(off))
    byunit={}
    for u in ('1','2'):
        a=[r for r in on if r['unit']==u];b=[r for r in off if r['unit']==u]
        byunit[u]=dict(start_pair_gaps_ms=[a[i+1]['tick_ms']-a[i]['tick_ms'] for i in (0,2)],
            stop_pair_gaps_ms=[b[i+1]['tick_ms']-b[i]['tick_ms'] for i in (0,2)],
            run_times_ms=[r['run_ms'] for r in b],
            repeated_stop_times_ms=[r['off_to_restart_ms'] for r in a if 'off_to_restart_ms' in r])
    fields=['at','previous_at','unit','output','channel','before','after','phase','tick','t','previous_t']
    with (DAY/'外机全部DO时序.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=fields,extrasaction='ignore');writer.writeheader();writer.writerows(q['edges'])
    m=json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'))
    assert inventory()==m['source_inventory']
    earlier=[]
    for p in paths:
        if p==path:continue
        a=json.loads(p.read_text('utf8'))
        earlier.append(dict(file=p.name,passed=a.get('passed'),restored=a.get('restored'),
            finished=a.get('finished'),error=a.get('error','')[:350]))
    result=dict(passed=True,board_report=path.name,cycles=4,versions='330 V10.88 /two316 V12.61 PRODUCTION',
        units=byunit,samples=samples,max_sample_gap_seconds=maxgap,fan_on_edges=len(on),fan_off_edges=len(off),
        all_compressor_and_fourway_GPIO_zero=True,profile1300_1299_zero=True,restored=q['restored'],
        final_aggregate_alarm=q['after']['indoor']['p']['861'],fault_read_rechecks=len(q.get('fault_read_rechecks',[])),
        prior_attempts=earlier,scope='Normal heating preparation/cancelled demand on isolated relay bench; actual GPIO latches and software timestamps. No actual49-day wait, contact voltage,loaded compressor or fan rotation claim.')
    (DAY/'板测独立验收.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    m.update(hardware_tested=True,hardware_test_scope='Two normal dual-fan preparation/cancelled-demand cycles per316; GPIO/64-bit stamps,30s minimums and15s action gap; restored')
    (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(m,ensure_ascii=False,indent=2),'utf8')
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
