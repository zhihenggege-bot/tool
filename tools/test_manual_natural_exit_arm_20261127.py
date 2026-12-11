"""Actual316 ARM: manual entry and natural timeout at positive/negative ambient."""
import json
from build_manual_defrost_v1083_20261127 import OUT,DAY
from test_defrost_lifecycle_arm import Firmware

def main():
    rows=[]
    for ambient,seconds in ((80,120),(-10,180),(0,180)):
        f=Firmware(OUT/'PRODUCTION/PSC316_V12.58_PRODUCTION.axf')
        f.var('BoardAddressSet',1)
        for a,v in {1:1,107:2,165:0,167:0,168:0,169:0,182:150,183:20,184:4,
            185:5,186:-20,187:100,188:15,189:16,190:400,191:2,192:3,1422:ambient}.items():f.p(a,v)
        for i in range(2):
            f.var('output',1,i,1);f.var('Comp',1,i,1);f.var('FinTemp',100,i,2)
        f.p(1410,1);f.call('DefrostProcess')
        assert f.var('DefComp0',index=0,width=4)==2
        f.p(1409,1);f.call('DefrostProcess');assert f.var('PSC316DefrostState')==1
        assert f.var('PSC316DefrostTimedMode')==0
        for sec in range(1,seconds+1):
            f.var('uc1s',1);f.var('Systick_1ms',sec*1000);f.call('DefrostProcess')
            expected=1 if sec<seconds else 2
            assert f.var('PSC316DefrostState')==expected
        rows.append(dict(ambient10=ambient,seconds=seconds,natural_state=2,manual_exit_sent=False,
            runtime=[f.var('PSC316DefrostRunTime',index=i,width=4) for i in range(2)],
            compressor_commands=[f.var('Comp',index=i,width=1) for i in range(2)]))
    p=DAY/'手动进入自动退出补测'/'ARM正负环温时长.json'
    p.write_text(json.dumps(dict(passed=True,cases=rows,scope='Compiled316 ARM full pulses from manual request; real subsecond phase tested separately'),ensure_ascii=False,indent=2),'utf8')
    print('MANUAL NATURAL TIMEOUT ARM PASS',rows)

if __name__=='__main__':main()
