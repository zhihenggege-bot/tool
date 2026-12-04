"""Exact ARM reproduction of active low-pressure reset loss; no hardware."""
import json
from test_defrost_lifecycle_arm import Firmware
from audit_dx_safety_arm_20261130 import defaults
from build_s01_ntc_20261203 import OUT
from board_s01_cool_heat_repeat_20261203 import DAY


def fixture(comp):
    f=Firmware(OUT/'PRODUCTION/PSC316_V12.63_PRODUCTION.axf');defaults(f)
    f.var('BoardAddressSet',1)
    for a,v in {1:1,25:2,27:60,60:5,107:2,1444:500,1446:500}.items():f.p(a,v)
    f.var('uc100ms',1)
    for c in (0,1):
        f.var('EnableCheckLow',1,c,4);f.var('CompRunTime',61,c,4)
        f.var('output',1,c,1);f.var('Comp',1,c,1)
    f.var('X01_En' if comp==0 else 'X03_En',1)
    return f


def main():
    checks=[];cases=[]
    def ck(label,actual,expected):
        checks.append(dict(label=label,actual=actual,expected=expected,passed=actual==expected))
        assert actual==expected,checks[-1]
    for comp in (0,1):
        f=fixture(comp)
        for _ in range(49):f.call('CompErrAction')
        ck(f'LP{comp+1} before5s alarm0',f.p(600+comp),0)
        f.call('CompErrAction');ck(f'LP{comp+1} 5s alarm1',f.p(600+comp),1)
        f.var('output',0,comp,1);f.var('Comp',0,comp,1);f.var('CompRunTime',0,comp,4)
        for _ in range(100):f.call('CompErrAction')
        ck(f'LP{comp+1} active fault remains while stopped without reset',f.p(600+comp),1)
        before=dict(alarm=f.p(600+comp),input=f.var('X01_En' if comp==0 else 'X03_En'),runtime=f.var('CompRunTime',index=comp,width=4))
        f.p(1402,1);f.call('ErrorReset')
        ck(f'LP{comp+1} reset erroneously clears still-active alarm',f.p(600+comp),0)
        for _ in range(600):f.call('CompErrAction')
        ck(f'LP{comp+1} stopped detection gate does not immediately reassert',f.p(600+comp),0)
        ck(f'LP{comp+1} actual low-pressure input remains active',f.var('X01_En' if comp==0 else 'X03_En'),1)
        after=dict(alarm=f.p(600+comp),input=f.var('X01_En' if comp==0 else 'X03_En'),runtime=f.var('CompRunTime',index=comp,width=4))
        # Once a subsequent run exceeds the startup mask, the same physical
        # low input can be detected again; do not mistake this for a fix.
        f.var('CompRunTime',61,comp,4)
        for _ in range(50):f.call('CompErrAction')
        ck(f'LP{comp+1} detects again only after running gate qualifies',f.p(600+comp),1)
        cases.append(dict(system=comp+1,before_reset=before,after_reset_still_low=after))
    result=dict(hardware_access=False,image=str(OUT/'PRODUCTION/PSC316_V12.63_PRODUCTION.axf'),
        reproduced=True,firmware_fixed=False,checks=checks,cases=cases,
        conclusion='低压故障未解除时复位可清600/601；停机使CompRunTime归零，重新检测被启动屏蔽挡住。板上已在两台一号系统复现。未证明真实负载或本轮曾发生压机再次带故障启动。')
    (DAY/'低压未解除复位缺陷_当前ARM对照.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    print('ACTIVE LOW RESET LOSS CONFIRMED IN BOTH SYSTEMS CURRENT ARM;',len(checks),'checks; NOT FIXED',flush=True)


if __name__=='__main__':main()
