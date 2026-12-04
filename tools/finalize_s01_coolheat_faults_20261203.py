"""Independent recovery, input restoration and complete normal/fault acceptance."""
import csv
import json
import struct
import time
import traceback
from pathlib import Path
from board_s01_cool_heat_repeat_20261203 import DAY,base
from build_s01_ntc_20261203 import OUT,inventory
from deploy_fan_clock_v1261_20261202 import BOARDS,gpio
from finalize_s01_ntc_20261203 import words

d=base.d
IMAGES={b:OUT/f'PRODUCTION/PSC{b}_V{v}_PRODUCTION.hex' for b,v in [('330','10.90'),('316','12.63')]}


def records(path):
    return [json.loads(s) for s in path.read_text('utf8').splitlines()]


def main():
    normal_path=max(DAY.glob('板测_*.json'));normal=json.loads(normal_path.read_text('utf8'))
    fault_path=max((DAY/'故障模拟').glob('板测_*.json'));fault=json.loads(fault_path.read_text('utf8'))
    prior_path=fault_path.parent/fault['prior_fault_segment']
    prior=json.loads(prior_path.read_text('utf8'))
    fault_parts=[(prior_path,prior),(fault_path,fault)]
    fault_cases=[r for _,part in fault_parts for r in part['fault_cases']]
    successful=[r for r in fault_cases if r['passed']]
    failures=[r for r in fault_cases if not r['passed']]
    analysis=json.loads((DAY/'独立验证分析.json').read_text('utf8'))
    dest=DAY/'最终独立恢复及故障验收.json';assert not dest.exists()
    q=dict(started=d.now(),passed=False,boards=[],fault_analysis=[],checks={},actual_power_cycle=False)
    def save():dest.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    try:
        checks=q['checks']
        checks['four_normal_rounds_independently_passed']=analysis['normal_rounds_operational_passed']
        checks['restore_alarm_cause_independently_verified']=analysis['restore_alarm_cause_verified']
        q['restore_phase_alarm_preserved']=dict(original_all_capture_alarm_free_check=
            analysis['checks']['no_aggregate_alarm_or_protective_stop'],
            evidence=analysis['restore_alarm_evidence'],
            note='四轮正常运行通过；恢复时超出制热启动环温条件的Y05脉冲单列，未将原始全程零报警判据改成通过')
        checks['normal_and_fault_settings_restored']=all(v.get('restored') and not v.get('cleanup_error') for v in (normal,prior,fault))
        checks['10_main_fault_groups_passed_and_recovered']=len(successful)==10 and all(
            all(r['checks'].values()) and r.get('recovery_passed') for r in successful)
        finding=json.loads((DAY/'低压未解除复位缺陷_当前ARM对照.json').read_text('utf8'))
        checks['active_LP_reset_failure_preserved_and_ARM_reproduced']=any(r['alarm']==600 for r in failures) and finding['reproduced']
        q['unfixed_findings']=[dict(id='LP_RESET',title='低压输入仍故障时正常复位清除报警；停机检测门槛未立即重新置位',
            board_units=[1,2],board_system=1,arm_systems=[1,2],firmware_fixed=False,
            prior_failed_case=failures[0]['label'],board_evidence=prior_path.name,
            arm_evidence='低压未解除复位缺陷_当前ARM对照.json')]
        probe_failed=next(r for r in fault['s01_cases'] if r['label']=='unit2 system1 exhaust probe failure')
        probe_trace=records(fault_path.parent/probe_failed['trace'])
        probe_rows=[r for r in probe_trace if probe_failed['started_t']<=r['t']<=probe_failed['ended_t']]
        probe_clears=any(a['parameters']['615']==1 and b['parameters']['615']==0 for a,b in zip(probe_rows,probe_rows[1:]))
        q['pending_probe_finding']=dict(label=probe_failed['label'],running_alarm_sustained_check=False,
            trace=probe_failed['trace'],rows=len(probe_rows),
            max_stimulus_gap_s=max(r['stimulus_gap_s'] for r in probe_rows),
            all_samples_invalid=all(r['ntc'][3]==9999 and r['sensor_status'][9]==1 for r in probe_rows),
            alarm_cleared_during_invalid_capture=probe_clears,
            affected_comp_always_off_after_initial_trip=all(r['gpio'][0]==0 for r in probe_rows if r['t']>probe_rows[0]['t']+8),
            root_cause='not_confirmed_input_continuity_or_reset_chain_pending')
        checks['failed_running_probe_alarm_case_preserved']=probe_clears and not probe_failed['passed']
        dense_path=max((DAY/'探头差异复核').glob('板测_*.json'));dense=json.loads(dense_path.read_text('utf8'))
        checks['dense_stopped_probe_recheck_complete_restored']=bool(dense.get('finished') and dense.get('restored'))
        q['pending_probe_finding']['dense_stopped_result']=dict(source=str(dense_path.relative_to(DAY)),passed=dense.get('passed'),
            cases=[dict(label=r['label'],checks=r['checks'],passed=r['passed']) for r in dense['s01_cases'] if r['checks']])
        checks['all3_raw_input_stimuli_released']=len(fault['raw_captures'])==3 and all(
            r.get('released') for r in fault['raw_captures'])
        checks['verified_images_match_current_sources']=inventory()==json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'))['source_inventory']
        raw=[r for p,_ in fault_parts for r in records(p.with_name(p.stem+'_保护输入及DO.jsonl'))]
        # Continuously check the healthy partners during one-system faults,
        # accounting for each board's actual polarity arrival and fault onset.
        for case in successful:
            if 'channel' not in case:continue
            ch=int(case['channel'][1:]);comp=case['affected_comp']
            end=case['sustained']['t'];begin=case['stimulus_at_t']
            rows=[z for z in raw if begin<=z['t']<=end]
            for unit in ('1','2'):
                active=next(z for z in rows if z['outdoor'][unit]['X_'+f'{ch:02}']==[1])
                alarm=next(z for z in rows if z['outdoor'][unit]['p'][str(case['alarm'])]==1)
                stopped=next(z for z in rows if (not any(z['outdoor'][unit]['gpio'][:2]) if comp is None else
                    z['outdoor'][unit]['gpio'][comp-1]==0))
                held=all(z['outdoor'][unit]['gpio'][2-comp]==1 and z['outdoor'][unit]['gpio'][6-comp]==1
                    for z in rows) if comp is not None else True
                item=dict(label=case['label'],unit=int(unit),active_input=active['outdoor'][unit]['at'],
                    alarm=alarm['outdoor'][unit]['at'],gpio_off=stopped['outdoor'][unit]['at'],
                    input_to_alarm_s=round(alarm['outdoor'][unit]['gpio_t']-active['outdoor'][unit]['gpio_t'],3),
                    input_to_gpio_off_s=round(stopped['outdoor'][unit]['gpio_t']-active['outdoor'][unit]['gpio_t'],3),
                    healthy_partner_held_continuously=held)
                q['fault_analysis'].append(item)
                checks[f"{case['label']}_unit{unit}_partner_continuity"]=held
        # All DO traces retain the sample interval, including one raw-stimulus
        # trace per NTC case and the untouched other board's actual GPIO.
        by_unit={1:[],2:[]}
        for z in raw:
            for unit,v in z['outdoor'].items():
                by_unit[int(unit)].append(dict(at=v['at'],t=v['gpio_t'],gpio=v['gpio'],phase=z['phase'],source='保护输入及DO'))
        for capture in fault['raw_captures']:
            for z in records(fault_path.parent/capture['path']):
                by_unit[int(z['name'][-1])].append(dict(at=z['at'],t=z['t'],gpio=z['gpio'],phase=z['phase'],source=capture['path']))
                for name,values in z['other_gpio'].items():
                    by_unit[int(name[-1])].append(dict(at=z['at'],t=z['t'],gpio=values,phase=z['phase'],source=capture['path']))
        edges=[]
        for unit,rows in by_unit.items():
            rows.sort(key=lambda z:z['t'])
            for a,b in zip(rows,rows[1:]):
                for ch,(old,new) in enumerate(zip(a['gpio'],b['gpio'])):
                    if old!=new:edges.append(dict(at=b['at'],unit=unit,output=f'Y{ch:02}',before=old,after=new,
                        phase=b['phase'],observation_gap_s=round(b['t']-a['t'],3),t=b['t'],source=b['source']))
        with (DAY/'故障模拟全部外机DO时序.csv').open('x',encoding='utf-8-sig',newline='') as f:
            w=csv.DictWriter(f,fieldnames=['at','unit','output','before','after','phase','observation_gap_s','t','source'])
            w.writeheader();w.writerows(sorted(edges,key=lambda z:z['t']))
        checks['normal_gate_and_formal_profile_in_fault_trace']=all(
            z['indoor']['p']['1299']==z['indoor']['p']['1300']==0 for z in raw)
        assert all(checks.values()),checks
        targets=BOARDS+[('330','50FF73067289515145451367','stm32f407ze')]
        for name,uid,target in targets:
            kind='330' if name=='330' else '316';sy=d.symbols(IMAGES[kind].with_suffix('.axf'))
            with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,
                options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000}) as ss:
                t=ss.target;row=dict(name=name,verified_bytes=d.verify(t,IMAGES[kind]),sha256=d.sha(IMAGES[kind]))
                current=words(t,sy,1,499)
                dynamic={1,107,115,118,119,166,167,259,373} if kind=='330' else {1,150,151,163,164}
                row['unexpected_configuration_differences']={str(i+1):[a,b] for i,(a,b) in
                    enumerate(zip(normal['settings_all_before'][name],current)) if a!=b and i+1 not in dynamic}
                assert not row['unexpected_configuration_differences'],row
                if kind=='316':
                    row['gpio']=gpio(t);assert not any(row['gpio'][:6])
                    row['faults']=words(t,sy,600,28);assert not any(row['faults'])
                    row['ambient_offset']=words(t,sy,1586,1)[0]
                    assert row['ambient_offset']==normal['ambient_offsets_before'][name[-1]]
                    row['runtime_seconds']={n:list(struct.unpack('<2I',bytes(t.read_memory_block8(sy[n],8))))
                        for n in ('CompTotalRunSeconds','OutdoorFanTotalRun')}
                else:
                    row['output']=list(t.read_memory_block8(sy['output'],24));assert not any(row['output'])
                    row['faults']=words(t,sy,594,34);assert not any(row['faults'])
                    row['state']={str(a):words(t,sy,a,1)[0] for a in (119,398,709,710,861,1298,1299,1300,1345)}
                    assert row['state']=={'119':0,'398':0,'709':0,'710':0,'861':0,'1298':300,'1299':0,'1300':0,'1345':0}
                    end=time.monotonic()+130
                    addresses={e['address'] for b in (normal,fault) for e in b['writes'] if 0<e['address']<500 and e['address']!=398}
                    while True:
                        mismatches={a:(t.read16(sy['Parameter']+2*a),t.read16(sy['Old_Parameter']+2*a)) for a in addresses
                            if t.read16(sy['Parameter']+2*a)!=t.read16(sy['Old_Parameter']+2*a)}
                        if not mismatches:break
                        assert time.monotonic()<end,('restore save shadow',mismatches)
                        time.sleep(.5)
                    row['restored_settings_save_shadow_matches']=True
                q['boards'].append(row);save()
        c=d.client()
        try:q['modbus_final']={str(a):c.read_holding_registers(1,a,n) for a,n in
            [(119,1),(398,1),(709,2),(861,1),(1298,3),(2622,18),(2602,8),(2876,8)]}
        finally:c.close()
        assert q['modbus_final']['2622']==[330,10,90,2026,12,3]+[316,12,63,2026,12,3]*2
        q.update(passed=False,acceptance_completed=True,covered_checks_passed=all(checks.values()),
                 status='completed_low_pressure_reset_confirmed_and_running_probe_alarm_pending',finished=d.now());save()
        for p,b in ((normal_path,normal),(fault_path,fault)):
            b['passed']=p==normal_path
            b['acceptance_status']='normal_operation_passed_restore_pulse_explained' if p==normal_path else 'completed_unfixed_low_pressure_reset_finding_retained'
            b['independent_acceptance']=str(dest)
            p.write_text(json.dumps(b,ensure_ascii=False,indent=2),'utf8')
        print('INDEPENDENT REVIEW COMPLETE; NORMAL ROUNDS AND MAIN FAULTS PASS; ACTIVE LOW RESET DEFECT NOT FIXED',flush=True)
    except BaseException:
        q.update(error=traceback.format_exc(),finished=d.now());save();raise


if __name__=='__main__':main()
