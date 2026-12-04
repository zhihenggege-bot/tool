"""Independent offline analysis of real GPIO/counters/Modbus with uncertainty."""
import csv
import json
from pathlib import Path
from deploy_three_findings_20261203 import DAY

FOURWAY_START_OVERRIDE=None
FOURWAY_STOP_OVERRIDE=None


def start_delay(phase):
    return FOURWAY_START_OVERRIDE if FOURWAY_START_OVERRIDE is not None else (60 if 'heating2' in phase else 30)


def stop_delay(phase):
    return FOURWAY_STOP_OVERRIDE if FOURWAY_STOP_OVERRIDE is not None else (30 if 'heating2' in phase else 0)


def records(p):
    result=[]
    for line in p.read_text('utf8').splitlines():
        try:result.append(json.loads(line))
        except json.JSONDecodeError:pass # retain complete records of active stream
    return result


def elapsed(a,b):
    return dict(observed_s=round(b['t']-a['t'],3),
                lower_s=round(b['previous_t']-a['t'],3),
                upper_s=round(b['t']-a['previous_t'],3))


def unpack(words):
    return [(words[i]<<16)|words[i+1] for i in range(0,len(words),2)]


def main():
    p=max(DAY.glob('板测_*.json'));q=json.loads(p.read_text('utf8'))
    segments=[DAY/q['source_segment'],p] if q.get('source_segment') else [p]
    parts=[records(s.with_suffix('.jsonl')) for s in segments]
    raw=[r for part in parts for r in part]
    runtime=[r for s in segments for r in records(s.with_name(s.stem+'_累计及显示.jsonl'))]
    # Derive edges from the flushed raw stream. The summary JSON is saved at
    # milestones and can lag the active stream by25s; mixing those timelines
    # would falsely label a fresh actual startup as a stable count mismatch.
    edges=[]
    for first,second in zip(raw,raw[1:]):
        for u in ('1','2'):
            a=first['outdoor'][u];b=second['outdoor'][u]
            for ch,(old,new) in enumerate(zip(a['gpio'],b['gpio'])):
                if old!=new:
                    edges.append(dict(at=b['at'],t=b['gpio_t'],previous_t=a['gpio_t'],unit=int(u),
                        channel=ch,output=f'Y{ch:02}',before=old,after=new,phase=second['phase'],tick=b['tick']))
    first_summary=json.loads(segments[0].read_text('utf8'))
    result=dict(source=p.name,segments=[s.name for s in segments],started=first_summary['started'],finished=q.get('finished'),
                execution_completed=q.get('sequence_completed',False),restored=q.get('restored',False),
                errors={n:q[n] for n in ('error','cleanup_error') if q.get(n)},snapshots=len(raw),
                max_sample_gap_s=max((b['t']-a['t'] for a,b in zip(raw,raw[1:])),default=0),
                max_within_segment_gap_s=max((b['t']-a['t'] for part in parts for a,b in zip(part,part[1:])),default=0),
                stopped_handoff_gaps=[dict(seconds=parts[i+1][0]['t']-part[-1]['t'],
                    from_at=part[-1]['at'],to_at=parts[i+1][0]['at'],
                    both_endpoints_stopped=part[-1]['indoor']['p']['398']==part[-1]['indoor']['p']['709']==0
                    and parts[i+1][0]['indoor']['p']['398']==parts[i+1][0]['indoor']['p']['709']==0
                    and all(not any(v['gpio'][:6]) for z in (part[-1],parts[i+1][0]) for v in z['outdoor'].values()))
                    for i,part in enumerate(parts[:-1])],
                compressor_run=[],compressor_stop=[],fan_run=[],fan_stop=[],
                load_intervals=[],unload_intervals=[],fourway_start=[],fourway_stop=[],
                runtime_checks=[],count119_mismatches=[],fan_handover_drops=[])
    for u in (1,2):
        for ch in range(4):
            es=[e for e in edges if e['unit']==u and e['channel']==ch]
            for a,b in zip(es,es[1:]):
                key=('compressor' if ch<2 else 'fan')+('_stop' if b['after'] else '_run')
                minimum=(120 if b['after'] else 180) if ch<2 else 30
                t=elapsed(a,b)
                result[key].append(dict(unit=u,channel=ch,phase=b['phase'],from_at=a['at'],to_at=b['at'],
                                        minimum_s=minimum,early_confirmed=t['upper_s']<minimum,**t))
        for ch in (0,1):
            last_on=None;last_off=None
            for e in [x for x in edges if x['unit']==u and x['channel'] in (ch,ch+4)]:
                if e['channel']==ch:
                    if e['after']:last_on=e
                    else:last_off=e
                elif e['after'] and last_on:
                    delay=start_delay(e['phase'])
                    result['fourway_start'].append(dict(unit=u,channel=ch,phase=e['phase'],
                        compressor_on=last_on['at'],valve_on=e['at'],configured_s=delay,**elapsed(last_on,e)))
                elif not e['after'] and last_off:
                    delay=stop_delay(e['phase'])
                    result['fourway_stop'].append(dict(unit=u,channel=ch,phase=e['phase'],
                        compressor_off=last_off['at'],valve_off=e['at'],configured_s=delay,**elapsed(last_off,e)))
    for flag,key in [(1,'load_intervals'),(0,'unload_intervals')]:
        es=sorted([e for e in edges if e['channel']<2 and e['after']==flag],key=lambda x:x['t'])
        for a,b in zip(es,es[1:]):
            if a['phase'].split()[0]!=b['phase'].split()[0]:continue
            result[key].append(dict(from_system=[a['unit'],a['channel']+1],to_system=[b['unit'],b['channel']+1],
                                    phase=b['phase'],**elapsed(a,b)))
    comp_edges=[e['t'] for e in edges if e['channel']<2]
    for z in raw:
        actual=sum(sum(v['gpio'][:2]) for v in z['outdoor'].values())
        distance=min((abs(z['t']-t) for t in comp_edges),default=1e9)
        if actual!=z['indoor']['p']['119'] and distance>5:
            result['count119_mismatches'].append(dict(at=z['at'],phase=z['phase'],gpio=actual,
                                                       count119=z['indoor']['p']['119']))
    # Only classify a handover failure when high ambient and a running system
    # remain; intentional demand removal and normal shutdown are excluded.
    for e in edges:
        if e['channel'] not in (2,3) or e['after'] or not e['phase'].startswith('cooling'):continue
        if any(w in e['phase'] for w in ('PID target0','all compressor','no-demand','finish','shutdown','stopped')):continue
        z=min(raw,key=lambda r:abs(r['outdoor'][str(e['unit'])]['gpio_t']-e['t']))
        v=z['outdoor'][str(e['unit'])]
        if sum(v['gpio'][:2]) and v['p']['1422']>250 and z['indoor']['p']['881']>0:
            result['fan_handover_drops'].append(e)
    # Every channel: monotonic totals, settled ON/OFF windows, and published
    # high/low words. Global-second accounting permits <=1s boundary uncertainty.
    for u in ('1','2'):
        for kind,offset in [('CompTotalRunSeconds',0),('OutdoorFanTotalRun',2)]:
            for ch in (0,1):
                rows=[(r,r['outdoor'][u]) for r in runtime]
                monotonic=all(b[1][kind][ch]>=a[1][kind][ch] for a,b in zip(rows,rows[1:]))
                windows=[]
                for flag in (0,1):
                    start=None
                    for ri,row in rows:
                        if row['gpio'][ch+offset]!=flag:
                            start=None;continue
                        if start is None:start=(ri,row);continue
                        a,first=start
                        # Require10s in one phase: exclude edge/phase boundaries.
                        if ri['phase']!=a['phase']:start=(ri,row);continue
                        dt=(row['tick']-first['tick'])/1000
                        if dt<10:continue
                        delta=row[kind][ch]-first[kind][ch]
                        passed=delta==0 if flag==0 else abs(delta-dt)<=1.2
                        windows.append(dict(state=flag,phase=ri['phase'],seconds=round(dt,3),delta=delta,passed=passed))
                        start=(ri,row)
                values=[r[1][kind][ch] for r in rows]
                result['runtime_checks'].append(dict(unit=int(u),kind=kind,channel=ch+1,
                    before=values[0],after=values[-1],added=values[-1]-values[0],monotonic=monotonic,
                    on_windows=sum(w['state']==1 for w in windows),off_windows=sum(w['state']==0 for w in windows),
                    windows=windows,passed=monotonic and bool(windows) and all(w['passed'] for w in windows)))
    mirrors=[]
    for z in runtime:
        if 'modbus' not in z:continue
        for u in ('1','2'):
            for kind,base in [('CompTotalRunSeconds',2602),('OutdoorFanTotalRun',2876)]:
                words=z['modbus'][str(base)]
                got=unpack(words)[(int(u)-1)*2:int(u)*2]
                current=z['outdoor'][u][kind]
                prior=[r['outdoor'][u][kind] for r in runtime if 0<=z['t']-r['t']<=45]
                for ch in (0,1):
                    low=min([v[ch] for v in prior]+[current[ch]])
                    # Monitor is a cache of bus feedback, not a synchronous
                    # sample of GPIO. Allow normal refresh plus1s scan boundary.
                    ok=low-1<=got[ch]<=current[ch]+1
                    mirrors.append(dict(at=z['at'],unit=int(u),kind=kind,channel=ch+1,
                                        shown=got[ch],current=current[ch],lag_seconds=current[ch]-got[ch],passed=ok))
    result['monitor_mirror_checks']=mirrors
    fan_action_gaps=[]
    for u in (1,2):
        es=sorted([e for e in edges if e['unit']==u and e['channel'] in (2,3)],key=lambda x:x['t'])
        for a,b in zip(es,es[1:]):fan_action_gaps.append(dict(unit=u,**elapsed(a,b)))
    result['fan_action_gaps']=fan_action_gaps
    result['eev_startup_observations']=[]
    for e in [x for x in edges if x['channel']<2 and x['after']]:
        z=min(raw,key=lambda r:abs(r['outdoor'][str(e['unit'])]['gpio_t']-e['t']))
        cooling=e['phase'].startswith('cooling')
        controller=z['indoor'] if cooling else z['outdoor'][str(e['unit'])]
        index=(e['unit']-1)*2+e['channel'] if cooling else e['channel']
        stamps=controller['symbols'].get('EEVPreopenTick',[])
        flags=controller['symbols'].get('EEVPreopenReadyFlag',[])
        stamp=int.from_bytes(bytes(stamps[index*8:index*8+8]),'little')
        result['eev_startup_observations'].append(dict(unit=e['unit'],compressor=e['channel']+1,
            at=e['at'],phase=e['phase'],controller='330' if cooling else '316',
            arrival_tick_ms=stamp,controller_tick_ms=controller['tick'],
            observed_wait_ms=controller['tick']-stamp,ready=flags[index] if index<len(flags) else None))
    result['fourway_board_clock_observations']=[]
    for u in ('1','2'):
        for ch in (0,1):
            prev=None
            for z in runtime:
                row=z['outdoor'][u]
                if prev is not None and not prev['gpio'][ch+4] and row['gpio'][ch+4]:
                    delay=start_delay(z['phase'])
                    stamp=row['FourActualStartTick'][ch]
                    closest=min(raw,key=lambda r:abs(r['outdoor'][u]['gpio_t']-row['t']))
                    actual_setting=closest['outdoor'][u]['p']['193']
                    result['fourway_board_clock_observations'].append(dict(unit=int(u),compressor=ch+1,
                        phase=z['phase'],at=row['at'],actual_start_tick_ms=stamp,
                        first_on_sample_tick_ms=row['tick'],elapsed_at_first_on_ms=row['tick']-stamp,
                        previous_off_elapsed_ms=prev['tick']-stamp,configured_s=delay,
                        actual316_setting_s=actual_setting,
                        first_on_sample_after_full_delay=row['tick']-stamp>=delay*1000))
                prev=row
    result['compressor_starts_per_round']={name:sum(e['channel']<2 and e['after'] and e['phase'].startswith(name) for e in edges)
                                           for name in ('cooling1','cooling2','heating1','heating2')}
    result['checks']={
        'completed_and_restored':result['execution_completed'] and result['restored'] and not result['errors'],
        'four_compressors_each_of_four_rounds':all(n==4 for n in result['compressor_starts_per_round'].values()),
        'normal_mode_and_production':all(z['indoor']['p']['1299']==z['indoor']['p']['1300']==0 for z in raw),
        'no_aggregate_alarm_or_protective_stop':all(z['indoor']['p']['861']==z['indoor']['p']['710']==0 for z in raw),
        'cooling_fourway_off':all(not any(v['gpio'][4:6]) for z in raw if z['indoor']['p']['236']==0 for v in z['outdoor'].values()),
        'no_confirmed_compressor_minimum_violation':not any(r['early_confirmed'] for k in ('compressor_run','compressor_stop') for r in result[k]),
        'no_confirmed_fan_minimum_violation':not any(r['early_confirmed'] for k in ('fan_run','fan_stop') for r in result[k]),
        'no_confirmed_fan_action_gap_below15':not any(r['upper_s']<15 for r in fan_action_gaps),
        'no_confirmed_action_gap_below30':not any(r['upper_s']<30 for k in ('load_intervals','unload_intervals') for r in result[k]),
        'no_high_ambient_fan_handover_drop':not result['fan_handover_drops'],
        'no_stable_count119_bounce':not result['count119_mismatches'],
        'fourway_start_no_confirmed_early':len(result['fourway_start'])==8 and not any(r['upper_s']<r['configured_s'] for r in result['fourway_start']),
        'fourway_board_clock_full_delay':len(result['fourway_board_clock_observations'])==8 and all(r['first_on_sample_after_full_delay'] for r in result['fourway_board_clock_observations']),
        'fourway_start_settings_received':len(result['fourway_board_clock_observations'])==8 and all(r['actual316_setting_s']==r['configured_s'] for r in result['fourway_board_clock_observations']),
        'fourway_stop_hold0_and30':len(result['fourway_stop'])==8 and all(r['upper_s']>=r['configured_s'] and r['lower_s']<=r['configured_s']+2 for r in result['fourway_stop']),
        'all8_runtime_channels_count_correctly':len(result['runtime_checks'])==8 and all(r['passed'] and r['on_windows'] and r['off_windows'] for r in result['runtime_checks']),
        'monitor_mirrors_follow_live_totals':bool(mirrors) and all(r['passed'] for r in mirrors),
    }
    result['passed']=all(result['checks'].values())
    (DAY/'独立验证分析.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    with (DAY/'全部外机DO时序.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        w=csv.writer(stream);w.writerow(['时刻','外机','端子','输出','阶段','前次采样时刻','板载毫秒'])
        for e in edges:w.writerow([e['at'],e['unit'],e['output'],e['after'],e['phase'],e['previous_t'],e['tick']])
    print(json.dumps(dict(checks=result['checks'],passed=result['passed'],snapshots=len(raw),
                         runtime_summary=[{k:v for k,v in r.items() if k!='windows'} for r in result['runtime_checks']]),ensure_ascii=False,indent=2))


if __name__=='__main__':main()
