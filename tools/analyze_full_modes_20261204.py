"""Read-only evidence analysis; observation intervals are not exact edge times."""
import csv
import json
import struct
from pathlib import Path
from collections import Counter

R=Path(__file__).resolve().parents[1]
DAY=R/'测试证据/正式冷热通风及锁定GPIO复测_20261204'
PIN_MAP=[['PC7','PC6','PD15','PD14'],['PB4','PD4','PD1','PD0']]
LEGAL={1,3,2,6,4,12,8,9}
DO_NAMES=['压机1','压机2','风机1','风机2','四通阀1','四通阀2','备用6','备用7']

def coils(r):
    _,pb,pc,pd=r
    return [(pc>>7&1)|(pc>>6&1)<<1|(pd>>15&1)<<2|(pd>>14&1)<<3,
            (pb>>4&1)|(pd>>4&1)<<1|(pd>>1&1)<<2|(pd&1)<<3]

def main():
    p=max(DAY.glob('板测_*.json'));q=json.loads(p.read_text('utf8'))
    z=dict(source=p.name,execution_completed=q.get('execution_completed',False),restored=q.get('restored',False),
           source_bound=q.get('source_inventory_matches'),errors=q.get('error'),raw_failures=q.get('raw_failures',[]),
           modes=q.get('mode_cases',[]),probe_completed=q.get('probe_completed',[]),eev=[],timing=[])
    edges=q['edges']
    demand_rows=[];previous_demand=None;normal_rows=[];z['indoor_steps']=[];previous_step=None
    for line in p.with_suffix('.jsonl').read_text('utf8').splitlines():
        row=json.loads(line);normal_rows.append(row);indoor=row['indoor'];pa=indoor['p']
        step=(pa['236'],pa['709'])
        if step!=previous_step:
            z['indoor_steps'].append(dict(at=indoor['at'],phase=row['phase'],mode=pa['236'],step=pa['709'],
                command=pa['398'],supply_fan=indoor['output'][3]))
        previous_step=step
        key=(pa['881'],indoor['requests'],[v['gpio'][:2] for v in row['outdoor'].values()])
        if key!=previous_demand:
            demand_rows.append(dict(at=row['at'],phase=row['phase'],demand_permille=pa['880'],target=pa['881'],
                requests=json.dumps(indoor['requests']),actual_GPIO=json.dumps(key[2])))
        previous_demand=key
    with (DAY/'PID需求_请求_实际压机变化.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(demand_rows[0]) if demand_rows else ['at']);w.writeheader();w.writerows(demand_rows)
    z['single_sample_sensor_observations']=[]
    for item in q.get('suspect_samples',[]):
        index=next(i for i,r in enumerate(normal_rows) if r['at']==item['at'])
        neighbors=[]
        for rr in normal_rows[max(index-1,0):index+2]:
            pp=rr['indoor']['p']
            neighbors.append(dict(at=rr['at'],faults={k:pp[k] for k in item['indoor']},
                alarm=pp['861'],protective_stop=pp['710'],indoor_Y05=rr['indoor']['output'][5]))
        z['single_sample_sensor_observations'].append(dict(first=item,neighbors=neighbors,
            next_read_clear=all(v==0 for v in neighbors[-1]['faults'].values()),
            no_alarm_or_protective_stop=all(r['alarm']==r['protective_stop']==r['indoor_Y05']==0 for r in neighbors)))
    (DAY/'单帧状态观察及相邻复读.json').write_text(json.dumps(z['single_sample_sensor_observations'],ensure_ascii=False,indent=2),'utf8')
    z['heating_eev_preopen']=[]
    for phase in ('heating1','heating2'):
        rr=[r for r in normal_rows if r['phase'].startswith(phase)]
        for unit in ('1','2'):
            for c in (0,1):
                item=dict(phase=phase,unit=int(unit),system=c+1)
                selectors=[('target200',lambda r:r['outdoor'][unit]['p'][str(805+c)]==200),
                    ('position200',lambda r:r['outdoor'][unit]['p'][str(809+c)]==200),
                    ('compressor_on',lambda r:r['outdoor'][unit]['gpio'][c]==1)]
                for key,test in selectors:
                    found=[r for r in rr if test(r)]
                    if found:item[key]=dict(at=found[0]['outdoor'][unit]['at'],t=found[0]['outdoor'][unit]['t'])
                if all(k in item for k in ('position200','compressor_on')):
                    item['arrival_to_comp_first_observed_s']=item['compressor_on']['t']-item['position200']['t']
                if all(k in item for k in ('position200','target200')):
                    item['movement_first_observed_s']=item['position200']['t']-item['target200']['t']
                z['heating_eev_preopen'].append(item)
    exported=[]
    for e in edges:
        u=e['unit'];ch=e['channel']
        exported.append(dict(at=e['at'],phase=e['phase'],unit=u,output=e['output'],
            function=DO_NAMES[ch] if u and ch<8 else '室内DO',before=e['before'],after=e['after'],
            monotonic_s=e['t'],previous_s=e.get('previous_t'),
            uncertainty_s=e['t']-e['previous_t'] if 'previous_t' in e else None,
            timing_usable='previous_t' in e and e['t']-e['previous_t']<=3))
    # Keep the continuous raw worker's fault-stage edges separately; the main
    # sampler intentionally yields SWD ownership and cannot date those edges.
    raw_edges=[];z['raw_acquisition']=[]
    for trace in DAY.glob(p.stem+'*_raw.jsonl'):
        previous=None;max_feed_gap=0;count=0
        for line in trace.read_text('utf8').splitlines():
            row=json.loads(line)
            count+=1;max_feed_gap=max(max_feed_gap,row['max_feed_gap_s'])
            if previous:
                for ch,(a,b) in enumerate(zip(previous['gpio'],row['gpio'])):
                    if a!=b:raw_edges.append(dict(at=row['at'],phase=row['phase'],unit=int(row['name'][-1]),
                        output=f'Y{ch:02}',function=DO_NAMES[ch],before=a,after=b,
                        monotonic_s=row['t'],previous_s=previous['t'],uncertainty_s=row['finished_t']-previous['t']))
            previous=row
        z['raw_acquisition'].append(dict(trace=trace.name,samples=count,max_feed_gap_s=max_feed_gap,
            passed=count>0 and max_feed_gap<.05))
    with (DAY/'故障模拟期间DO首次观测时序.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(raw_edges[0]) if raw_edges else ['at']);w.writeheader();w.writerows(raw_edges)
    with (DAY/'全部DO首次观测时序.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(exported[0]) if exported else ['at']);w.writeheader();w.writerows(exported)
    for prefix in ('heating1','heating2','cooling1','cooling2'):
        ee=[e for e in edges if e['phase'].startswith(prefix) and e['unit'] and e['after']==1
            and e['t']-e.get('previous_t',e['t'])<=3]
        starts=sorted([e for e in ee if e['channel']<2],key=lambda e:e['t'])
        prev=None
        for e in starts:
            z.setdefault('global_start_order',[]).append(dict(phase=prefix,unit=e['unit'],system=e['channel']+1,
                at=e['at'],gap_s=None if prev is None else e['t']-prev['t']))
            prev=e
        for u in (1,2):
            item=dict(phase=prefix,unit=u,outputs={})
            for ch in range(6):
                found=[e for e in ee if e['unit']==u and e['channel']==ch]
                if found:item['outputs'][DO_NAMES[ch]]=dict(at=found[0]['at'],t=found[0]['t'],
                    observation_gap=found[0]['t']-found[0]['previous_t'])
            oo=item['outputs']
            if '压机1' in oo and '压机2' in oo:
                item['compressor_start_gap_s']=abs(oo['压机2']['t']-oo['压机1']['t'])
            for c in (1,2):
                if f'压机{c}' in oo and f'四通阀{c}' in oo:
                    item[f'fourway{c}_after_comp_s']=oo[f'四通阀{c}']['t']-oo[f'压机{c}']['t']
            z['timing'].append(item)
    z['minimum_compressor_times']=[]
    for u in (1,2):
        for ch in (0,1):
            ee=[e for e in edges if e['unit']==u and e['channel']==ch and e['t']-e.get('previous_t',e['t'])<=3]
            for before,after in zip(ee,ee[1:]):
                run=before['after']==1 and after['after']==0
                stop=before['after']==0 and after['after']==1
                eligible_run=run and before['phase'].startswith(('heating2','cooling1','cooling2')) and \
                    ('unloading' in after['phase'] or 'normal shutdown' in after['phase'])
                eligible_stop=stop and after['phase'].startswith(('heating2','cooling1','cooling2')) and \
                    ('unloading' in before['phase'] or 'normal shutdown' in before['phase'])
                if not(eligible_run or eligible_stop):continue
                threshold=180 if run else 120
                lower=after['previous_t']-before['t'];upper=after['t']-before['previous_t']
                z['minimum_compressor_times'].append(dict(unit=u,system=ch+1,kind='run' if run else 'stop',
                    from_at=before['at'],to_at=after['at'],from_phase=before['phase'],to_phase=after['phase'],
                    observed_s=after['t']-before['t'],lower_s=lower,upper_s=upper,required_s=threshold,
                    conclusion='pass' if lower>=threshold else 'fail' if upper<threshold else 'sampling_interval_overlaps_threshold'))
    gpio_export=[]
    for case in q.get('eev_completed',[]):
        rows=[json.loads(s) for s in (DAY/case['trace']).read_text('utf8').splitlines()]
        data=list(struct.iter_unpack('<dIII',(DAY/case['coil_trace']).read_bytes()))
        result=dict(name=case['name'],trace=case['trace'],coil_trace=case['coil_trace'],stages=[])
        for suffix,direction in [('highSH opening',1),('lowSH closing',-1)]:
            rr=[r for r in rows if r['phase'].endswith(suffix)]
            assert rr
            points=[r for r in data if rr[0]['t']<=r[0]<=rr[-1]['finished_t']]
            item=dict(stage=suffix,from_at=rr[0]['at'],to_at=rr[-1]['at'],samples=len(points),channels=[])
            for c in (0,1):
                pp=[coils(r)[c] for r in points]
                changes=[(a,b) for a,b in zip(points,points[1:]) if coils(a)[c]!=coils(b)[c]]
                target=[r['parameters'][str(805+c)] for r in rr]
                position=[r['parameters'][str(809+c)] for r in rr]
                delta=position[-1]-position[0]
                cc=dict(system=c+1,pins=PIN_MAP[c],patterns=sorted(set(pp)),
                    legal_energized_patterns=sorted(set(pp)&LEGAL),transitions=len(changes),
                    target_first=target[0],target_last=target[-1],position_first=position[0],position_last=position[-1],
                    passed=len(changes)>=4 and len(set(pp)&LEGAL)>=4 and delta*direction>0)
                item['channels'].append(cc)
                for a,b in changes:
                    for pin_i,pin in enumerate(PIN_MAP[c]):
                        v0=coils(a)[c]>>pin_i&1;v1=coils(b)[c]>>pin_i&1
                        if v0!=v1:gpio_export.append(dict(unit=case['name'],system=c+1,pin=pin,
                            monotonic_s=b[0],previous_s=a[0],before=v0,after=v1,phase=suffix))
            item['passed']=all(c['passed'] for c in item['channels']);result['stages'].append(item)
        result['passed']=all(s['passed'] for s in result['stages']);z['eev'].append(result)
    with (DAY/'EEV实际GPIO电平变化.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(gpio_export[0]) if gpio_export else ['unit']);w.writeheader();w.writerows(gpio_export)
    z['normal_mode_sequences_complete']=len(z['modes'])==3 and z['execution_completed'] and z['restored'] and not z['errors']
    z['supplement_complete']=set(z['probe_completed'])=={'外机1','外机2'} and len(z['eev'])==2 and all(c['passed'] for c in z['eev'])
    z['supplement_complete'] &= len(z['raw_acquisition'])==4 and all(c['passed'] for c in z['raw_acquisition'])
    final=DAY/'独立最终停机及参数复读.json'
    z['independent_final_readback']=json.loads(final.read_text('utf8')) if final.exists() else None
    z['all_requested_items_passed']=bool(z['normal_mode_sequences_complete'] and z['supplement_complete']
        and not z['raw_failures'] and z['independent_final_readback'] and z['independent_final_readback']['passed']
        and not any(t['conclusion']=='fail' for t in z['minimum_compressor_times']))
    (DAY/'独立验收分析.json').write_text(json.dumps(z,ensure_ascii=False,indent=2),'utf8')
    print(json.dumps(z,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
