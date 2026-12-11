"""Independent final version/GPIO/configuration/save-shadow audit, no writes."""
import json
import struct
import time
from pathlib import Path
from test_defrost_lifecycle_arm import Firmware
from diagnose_manual_do_20261126 import BOARDS
import deploy_production_v1064_v1246_20261118 as d
from build_pid_deadband_v1087_20261202 import OUT,R
from build_normal_stop_v1070_20261119 import inventory

DAY=R/'测试证据/PID死区待启动修复_V1087_20261202'


def main():
    dest=DAY/'最终独立核对.json'
    assert not dest.exists()
    q=dict(started=d.now(),readonly=True,boards=[],passed=False)
    m=json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'))
    q['source_inventory_matches']=inventory()==m['source_inventory'];assert q['source_inventory_matches']
    c=d.client()
    try:
        q['modbus']={str(a):c.read_holding_registers(1,a,n) for a,n in ((398,1),(709,2),(1300,1),(1299,1),(160,1),(258,1),
            (250,4),(2622,18),(861,1),(1555,2),(1625,2),(1153,8))}
        assert q['modbus']['398']==q['modbus']['709'][:1]==q['modbus']['1300']==q['modbus']['1299']==[0]
        assert q['modbus']['160']==[160] and q['modbus']['258']==[10] and q['modbus']['250']==[1,1,1,1]
        assert q['modbus']['2622']==[330,10,87,2026,12,2]+[316,12,60,2026,12,1]*2
    finally:c.close()
    for b in BOARDS:
        kind='330' if b[0]=='330' else '316'
        image=OUT/'PRODUCTION/PSC330_V10.87_PRODUCTION.hex' if kind=='330' else R/'.codex-tmp/s02_s04_v1084_v1260_20261201/PRODUCTION/PSC316_V12.60_PRODUCTION.hex'
        sy=Firmware(image.with_suffix('.axf')).symbols
        with d.ConnectHelper.session_with_chosen_probe(unique_id=b[1],target_override=b[2],options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000}) as ss:
            t=ss.target
            def mem(a,n):
                base=a&~3;count=(a-base+n+3)//4
                v=struct.pack('<'+'I'*count,*t.read_memory_block32(base,count));return v[a-base:a-base+n]
            def params(a,n):return list(struct.unpack('<'+'h'*n,mem(sy['Parameter'][0]+2*a,2*n)))
            row=dict(label=b[0],output=list(mem(*sy['output'])))
            if kind=='330':
                row['flash_verified_bytes']=d.verify(t,image)
                deadline=time.monotonic()+45
                while True:
                    state=t.read8(sy['IndoorParameterSaveState'][0])
                    current=mem(sy['Parameter'][0]+2,998);shadow=mem(sy['Old_Parameter'][0]+2,998)
                    if state==0 and current==shadow:break
                    assert time.monotonic()<deadline,('storage pending',state)
                    time.sleep(.2)
                row['storage_idle_and_shadow_matches']=True
                original=json.loads((DAY/'烧录记录.json').read_text('utf8'))['settings_before']['1']
                actual=params(1,499)
                row['settings_differences']={str(i+1):[x,y&65535] for i,(x,y) in enumerate(zip(original,actual)) if x!=(y&65535)}
                ignored={1,107,115,118,119,166,167,259,373}
                row['unexpected_settings_differences']={a:v for a,v in row['settings_differences'].items() if int(a) not in ignored}
                assert not row['unexpected_settings_differences'],row['unexpected_settings_differences']
                assert row['output'][3]==0,'supply fan remained on'
            else:
                row['unit']=params(197,1)[0]
                pb=t.read32(0x40010c0c);pd=t.read32(0x4001140c)
                row['gpio']=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)]
                row['LP_faults610611']=params(610,2)
                assert not any(row['gpio'][:6]),row
            q['boards'].append(row)
    q.update(passed=True,finished=d.now())
    dest.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print('FINAL INDEPENDENT AUDIT PASS',dest,flush=True)


if __name__=='__main__':main()
