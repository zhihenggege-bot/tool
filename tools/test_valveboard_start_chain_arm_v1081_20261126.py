"""Actual board fault -> switch -> normal start chain and HMI write guards."""
import json
from test_factory_fix_v1080_20261126 import Bus
from build_valveboard_gate_v1081_20261126 import OUT,DAY

def main():
    b=Bus(firmware_path=OUT/'PRODUCTION/PSC330_V10.81_PRODUCTION.axf');f=b.f;checks=[]
    def ck(n,a,e):checks.append(dict(name=n,actual=a,expected=e,passed=a==e));assert a==e,checks[-1]
    f.var('Systick_1ms',60000)
    for i in range(28):f.var('SensorStatus',1,i,1)
    for a in range(594,648):f.p(a,0)
    f.p(163,0);f.p(248,0);f.p(166,0);f.call('SwitchStatusProcess')
    f.p(610,1);f.call('BoardErrAction');f.p(398,1);f.call('SwitchStatusProcess')
    ck('610 is still genuine globalstop',[f.p(710),f.p(700),f.p(398)],[1,2,0])
    f.p(610,0);f.call('BoardErrAction');f.call('SwitchStatusProcess');f.p(398,1);f.call('SwitchStatusProcess')
    ck('cleared unused610 accepts normal localstart',[f.p(710),f.p(700),f.p(398)],[0,4,1])
    f.p(236,0);f.p(1,0);f.call('SysBoardAction');ck('normal mode actually enters startup',f.p(709),1)
    for gate,state in ((0,0),(0,2),(1,2)):
        f.p(1300,gate);f.p(709,state)
        for port in range(1,7):
            for fn in (6,16):
                for a in (1302,1310,2892,2900):
                    f.p(a,0);b.write(port,fn,a,1);ck(f'gate{gate}/state{state}/port{port}/FC{fn}/{a}',f.p(a),0)
    (DAY/'ARM_start_and_guards.json').write_text(json.dumps(dict(passed=True,checks=checks),indent=2),'utf8')
    print('ACTUAL ARM STARTCHAIN AND NORMAL GUARDS PASS',len(checks),flush=True)

if __name__=='__main__':main()
