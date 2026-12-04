"""Independent S01 trace acceptance, DO edge export and stopped readback."""
import csv
import json
import struct
import time
import traceback
from pathlib import Path

from build_s01_ntc_20261203 import OUT,DAY,inventory
import deploy_production_v1064_v1246_20261118 as d
from deploy_fan_clock_v1261_20261202 import BOARDS,gpio

IMAGES={b:OUT/f'PRODUCTION/PSC{b}_V{v}_PRODUCTION.hex' for b,v in [('330','10.90'),('316','12.63')]}


def words(t,sy,a,n):
    lo=(sy['Parameter']+2*a)&~3;off=sy['Parameter']+2*a-lo
    count=(off+n*2+3)//4
    data=struct.pack('<'+'I'*count,*t.read_memory_block32(lo,count))
    return list(struct.unpack('<'+'H'*n,data[off:off+2*n]))


def main():
    source=max(DAY.glob('板测_*.json'))
    q=json.loads(source.read_text('utf8'))
    assert q.get('finished') and q.get('sequence_completed') and q.get('restored'),source
    assert not q.get('error') and not q.get('cleanup_error')
    dest=DAY/'独立验收及恢复复核.json';assert not dest.exists()
    result=dict(started=d.now(),source=source.name,passed=False,actual_power_cycle=False,
        scope='当前构建ARM＋板上原始NTC输入模拟；动力负载断开，GPIO非继电器触点或真实高温测量',boards=[],timing=[],checks={})
    def save():dest.write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    try:
        checks=result['checks']
        checks['source_inventory_matches_build']=inventory()==json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'))['source_inventory']
        checks['all_board_cases_passed']=all(c['passed'] and all(c['checks'].values()) for c in q['s01_cases'])
        checks['all_raw_stimuli_released']=len(q['raw_captures'])==5 and all(c.get('released') for c in q['raw_captures'])
        checks['all_original_settings_restored']=q['restored'] and not q['restoration_differences']
        for case in q['s01_cases']:
            if 'exhaust' in case['label'] and any(case['label'].endswith(' '+str(t)+'C') for t in (128,135,145,149)):
                comp=int(case['label'].split('exhaust')[1][0])-1
                rows=[json.loads(s) for s in (DAY/case['trace']).read_text('utf8').splitlines()]
                rows=[r for r in rows if case['started_t']+.8<=r['t']<=case['ended_t']]
                checks[case['label']+'_not_masked_by_manual_latch']=bool(rows) and all(
                    r['latches'][2+comp]==0 and r['parameters'][str(602+comp)]==1 and
                    r['ntc'][3+comp]>0 and r['gpio'][comp]==0 for r in rows)
        all_rows=[]
        for name in [source.with_suffix('.jsonl').name]+[v['path'] for v in q['raw_captures']]:
            for line in (DAY/name).read_text('utf8').splitlines():
                r=json.loads(line)
                if 'outdoor' in r:
                    for u,v in r['outdoor'].items():
                        all_rows.append(dict(unit=int(u),t=v['gpio_t'],at=v['at'],gpio=v['gpio'],phase=r['phase'],source=name))
                elif r['name']!='330':
                    all_rows.append(dict(unit=int(r['name'][-1]),t=r['t'],at=r['at'],gpio=r['gpio'],phase=r['phase'],source=name))
        edges=[];previous={}
        for r in sorted(all_rows,key=lambda r:r['t']):
            old=previous.get(r['unit'])
            if old:
                for ch,(a,b) in enumerate(zip(old['gpio'],r['gpio'])):
                    if a!=b:edges.append(dict(at=r['at'],unit=r['unit'],output=f'Y{ch:02}',before=a,after=b,
                        t=r['t'],previous_t=old['t'],observation_gap_s=round(r['t']-old['t'],4),phase=r['phase'],source=r['source']))
            previous[r['unit']]=r
        with (DAY/'全部外机DO时序.csv').open('x',encoding='utf-8-sig',newline='') as stream:
            w=csv.DictWriter(stream,fieldnames=['at','unit','output','before','after','t','previous_t','observation_gap_s','phase','source'])
            w.writeheader();w.writerows(edges)
        result['gpio_edges']=len(edges)
        for unit in (1,2):
            for comp in (0,1):
                c=next(c for c in q['s01_cases'] if c['label']==f'外机{unit} exhaust{comp+1} 120C')
                rows=[json.loads(s) for s in (DAY/c['trace']).read_text('utf8').splitlines()]
                rows=[r for r in rows if c['started_t']<=r['t']<=c['ended_t']]
                valid=next(r for r in rows if abs(r['ntc'][3+comp]-1200)<=2)
                alarm=next(r for r in rows if r['parameters'][str(602+comp)]==1)
                off=next(r for r in rows if r['gpio'][comp]==0)
                item=dict(unit=unit,system=comp+1,first_120C=valid['at'],first_alarm=alarm['at'],first_gpio_off=off['at'],
                    high_input_to_alarm_s=round(alarm['t']-valid['t'],4),high_input_to_gpio_off_s=round(off['t']-valid['t'],4),
                    gpio_off_not_before_high_input=off['t']>=valid['t'],
                    healthy_partner_stayed_on=all(r['gpio'][1-comp]==1 for r in rows),
                    configured_confirmation_s=alarm['parameters']['25'])
                result['timing'].append(item)
                checks[f'{unit}_{comp+1}_high_protection_timing_and_partner']=bool(
                    item['gpio_off_not_before_high_input'] and item['healthy_partner_stayed_on'] and
                    1.4<=item['high_input_to_alarm_s']<=3.5 and
                    0<=item['high_input_to_gpio_off_s']-item['high_input_to_alarm_s']<=1)
        assert all(checks.values()),checks
        targets=BOARDS+[('330','50FF73067289515145451367','stm32f407ze')]
        for name,uid,target in targets:
            kind='330' if name=='330' else '316';sy=d.symbols(IMAGES[kind].with_suffix('.axf'))
            with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,
                 options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000}) as ss:
                t=ss.target;row=dict(name=name,verified_bytes=d.verify(t,IMAGES[kind]),image_sha256=d.sha(IMAGES[kind]))
                current=words(t,sy,1,499);old=q['settings_all_before'][name]
                dynamic={1,107,115,118,119,166,167,259,373} if kind=='330' else {1,150,151,163,164}
                row['configuration_differences']={str(i+1):[a,b] for i,(a,b) in enumerate(zip(old,current)) if a!=b}
                row['unexpected_configuration_differences']={a:v for a,v in row['configuration_differences'].items() if int(a) not in dynamic}
                assert not row['unexpected_configuration_differences'],row
                if kind=='316':
                    row['gpio']=gpio(t);assert not any(row['gpio'][:6])
                    row['faults']=words(t,sy,600,28);assert not any(row['faults'])
                    row['ambient_offset']=words(t,sy,1586,1)[0]
                    assert row['ambient_offset']==q['ambient_offsets_before'][name[-1]]
                    row['runtime_seconds']={n:list(struct.unpack('<2I',bytes(t.read_memory_block8(sy[n],8)))) for n in ('CompTotalRunSeconds','OutdoorFanTotalRun')}
                else:
                    row['output']=list(t.read_memory_block8(sy['output'],24));assert not any(row['output'])
                    row['faults']=words(t,sy,594,34);assert not any(row['faults'])
                    row['stopped_and_production']={str(a):words(t,sy,a,1)[0] for a in (119,398,709,710,861,1298,1299,1300,1345)}
                    assert row['stopped_and_production']=={'119':0,'398':0,'709':0,'710':0,'861':0,'1298':300,'1299':0,'1300':0,'1345':0}
                    # Confirm the EEPROM shadow catches up after restoring normal
                    # settings. This is not a physical power-cycle acceptance.
                    addresses={e['address'] for e in q['writes'] if 0<e['address']<500 and e['address']!=398}
                    end=time.monotonic()+130
                    while True:
                        mismatches={a:(t.read16(sy['Parameter']+a*2),t.read16(sy['Old_Parameter']+a*2)) for a in addresses
                                    if t.read16(sy['Parameter']+a*2)!=t.read16(sy['Old_Parameter']+a*2)}
                        if not mismatches:break
                        assert time.monotonic()<end,('save shadow mismatch',mismatches)
                        time.sleep(.5)
                    row['restored_settings_shadow_matches']=True
                result['boards'].append(row);save()
        c=d.client()
        try:
            result['final_modbus']={str(a):c.read_holding_registers(1,a,n) for a,n in
                [(119,1),(398,1),(709,2),(861,1),(1298,3),(1345,1),(2622,18),(2602,8),(2876,8)]}
        finally:c.close()
        v=result['final_modbus']
        assert v['2622']==[330,10,90,2026,12,3]+[316,12,63,2026,12,3]*2
        assert v['119']==v['398']==v['861']==[0] and v['709']==[0,0] and v['1298']==[300,0,0]
        result.update(passed=True,finished=d.now());save()
        q['passed']=True;q['acceptance_status']='passed_current_S01_scope';q['independent_acceptance']=dest.name
        source.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
        print('S01 INDEPENDENT ACCEPTANCE AND RESTORE PASS',dest,flush=True)
    except BaseException:
        result.update(error=traceback.format_exc(),finished=d.now());save();raise


if __name__=='__main__':main()
