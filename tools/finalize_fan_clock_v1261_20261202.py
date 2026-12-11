"""Read-only source/version/stopped/settings/EEPROM-shadow final checks."""
import json
import struct
import time
from build_fan_clock_v1261_20261202 import R,OUT,DAY
from build_normal_stop_v1070_20261119 import inventory
import deploy_production_v1064_v1246_20261118 as d
from deploy_fan_clock_v1261_20261202 import BOARDS,gpio


def main():
    board=next(json.loads(p.read_text('utf8')) for p in reversed(sorted(DAY.glob('板测_*.json')))
        if json.loads(p.read_text('utf8')).get('passed'))
    deploy=json.loads((DAY/'烧录记录.json').read_text('utf8'))
    result=dict(started=d.now(),readonly=True,passed=False,boards=[])
    manifest=json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'))
    assert inventory()==manifest['source_inventory']
    c=d.client()
    try:
        result['modbus']={str(a):c.read_holding_registers(1,a,n) for a,n in
            [(398,1),(709,2),(1300,1),(1298,2),(258,1),(161,1),(236,1),(250,4),(861,1),(2622,18),(2534,1),(2550,1)]}
        v=result['modbus'];assert v['398']==v['709'][:1]==v['1300']==[0],v
        assert v['1298']==[300,0] and v['2622']==[330,10,88,2026,12,2]+[316,12,61,2026,12,2]*2,v
    finally:c.close()
    for name,uid,target in [('330','50FF73067289515145451367','stm32f407ze')]+BOARDS:
        image=R/'.codex-tmp/optional_ntc_v1088_20261202/PRODUCTION/PSC330_V10.88_PRODUCTION.axf' if name=='330' else OUT/'PRODUCTION/PSC316_V12.61_PRODUCTION.axf'
        sy=d.symbols(image)
        with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,
                options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000}) as ss:
            t=ss.target
            def words(a,n):return list(struct.unpack('<'+'H'*n,bytes(t.read_memory_block8(sy['Parameter']+2*a,2*n))))
            actual=words(1,499)
            expected=[board['config_before'][str(i)] for i in range(1,500)] if name=='330' else next(r['settings_before'] for r in deploy['boards'] if r['board']==name)
            differences={str(i+1):[a,b] for i,(a,b) in enumerate(zip(expected,actual)) if a!=b}
            allowed={1,107,115,118,119,166,167,259,373} if name=='330' else {150,151,163,164}
            unexpected={a:v for a,v in differences.items() if int(a) not in allowed}
            assert not unexpected,(name,unexpected)
            row=dict(board=name,settings_differences=differences,unexpected_settings_differences=unexpected)
            deadline=time.monotonic()+45
            while True:
                addresses=(161,236,250,251,252,253,258) if name=='330' else (493,)
                actual=[t.read16(sy['Parameter']+2*a) for a in addresses]
                shadow=[t.read16(sy['Old_Parameter']+2*a) for a in addresses]
                if actual==shadow:break
                assert time.monotonic()<deadline,(name,'EEPROM shadow not settled')
                time.sleep(.2)
            row['saved_shadow_restored']=True
            if name!='330':
                row['gpio']=gpio(t);assert not any(row['gpio'][:6]),row
                row['NTC0_offset']=words(1586,1)[0];assert row['NTC0_offset']==0,row
                row['faults600_627']=words(600,28)
                assert not any(row['faults600_627']),row
            result['boards'].append(row)
    result.update(passed=True,finished=d.now())
    (DAY/'最终独立核对.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
