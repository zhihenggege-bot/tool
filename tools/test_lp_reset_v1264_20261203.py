"""Exact old/new ARM checks for LP reset, recovery and unchanged startup mask."""
import json
import traceback
from test_defrost_lifecycle_arm import Firmware
from audit_dx_safety_arm_20261130 import defaults
from build_lp_reset_v1264_20261203 import OLD,OUT,DAY

NEW=OUT/'PRODUCTION/PSC316_V12.64_PRODUCTION.axf'
PREVIOUS=OLD/'PSC316_V12.63_PRODUCTION.axf'
ROWS=[]


def ck(label,actual,expected,**context):
    r=dict(label=label,actual=actual,expected=expected,passed=actual==expected,**context)
    ROWS.append(r);assert r['passed'],r


def fixture(image=NEW,mode=1,pressure_mode=2):
    f=Firmware(image);defaults(f);f.var('BoardAddressSet',1)
    for a,v in {1:mode,25:2,26:3,27:60,54:150,60:5,107:pressure_mode,
                1443:1000,1444:500,1445:1000,1446:500}.items():f.p(a,v)
    for ch in range(4):
        cfg=302+12*ch
        for off,v in {0:1,1:1,2:400,3:2000,9:400}.items():f.p(cfg+off,v)
        f.var('AI',1000,ch,2)
    for c in (0,1):
        f.var('EnableCheckLow',1,c,4);f.var('CompRunTime',61,c,4)
        f.var('Comp',1,c,1);f.var('output',1,c,1)
    f.var('uc100ms',1)
    return f


def stop(f,c):
    f.var('Comp',0,c,1);f.var('output',0,c,1);f.var('CompRunTime',0,c,4)


def reset(f):f.p(1402,1);f.call('ErrorReset')


def tests():
    # Actual old defect and actual fixed behavior, both systems.
    for c in (0,1):
        for image,fixed in ((PREVIOUS,False),(NEW,True)):
            f=fixture(image);f.var('X01_En' if c==0 else 'X03_En',1)
            for _ in range(50):f.call('CompErrAction')
            ck('low fault confirmed after5s',f.p(600+c),1,system=c+1,fixed=fixed)
            stop(f,c);reset(f)
            ck('reset with active low input',f.p(600+c),int(fixed),system=c+1,fixed=fixed)
            for _ in range(1400):f.call('CompErrAction')
            ck('stopped140s active alarm after reset',f.p(600+c),int(fixed),system=c+1,fixed=fixed)
            if fixed:
                for _ in range(3):reset(f);f.call('CompErrAction')
                ck('repeated reset cannot release active alarm',f.p(600+c),1,system=c+1)
                f.var('Comp',1,c,1);f.call('ErrorProcess')
                ck('fault still stops corresponding command',f.var('Comp',index=c,width=1),0,system=c+1)
                ck('healthy partner remains commanded',f.var('Comp',index=1-c,width=1),1,system=c+1)
                f.var('X01_En' if c==0 else 'X03_En',0);f.call('CompErrAction')
                ck('original automatic recovery after valid input returns',f.p(600+c),0,system=c+1)
    # Each reset is followed by the normal detector. Its old invalid9999
    # recovery path would otherwise undo a reset-only patch on the next scan.
    for c in (0,1):
        for pressure_mode in (1,2):
            for cause in ('switch','pressure_low','raw_invalid','configured_invalid','disabled','zero_span','sentinel','healthy','threshold'):
                f=fixture(pressure_mode=pressure_mode);cfg=302+12*(c+2);a=1444+2*c
                f.p(600+c,1);stop(f,c)
                if cause=='switch':f.var('X01_En' if c==0 else 'X03_En',1)
                elif cause=='pressure_low':f.p(a,149)
                elif cause=='raw_invalid':f.var('SensorStatus',1,c+2,1);f.p(a,9999)
                elif cause=='configured_invalid':f.p(cfg+9,1100);f.p(a,9999)
                elif cause=='disabled':f.p(cfg,0);f.p(a,9999)
                elif cause=='zero_span':f.p(cfg+3,400);f.p(a,9999)
                elif cause=='sentinel':f.p(a,9999)
                elif cause=='threshold':f.p(a,150)
                expected=int(cause not in ('healthy','threshold'))
                reset(f);f.call('SensorErrAction');f.call('CompErrAction')
                ck('same-scan reset and recovery validity',f.p(600+c),expected,
                    system=c+1,pressure_mode=pressure_mode,cause=cause)
                for _ in range(60):f.call('SensorErrAction');f.call('CompErrAction')
                ck('validity retained after probe confirmation interval',f.p(600+c),expected,
                    system=c+1,pressure_mode=pressure_mode,cause=cause)
    for c in (0,1):
        f=fixture(pressure_mode=0);f.p(1444+2*c,9999);f.p(302+12*(c+2),0)
        f.var('SensorStatus',1,c+2,1);f.p(600+c,1);stop(f,c);reset(f)
        ck('mechanical-only mode does not require uninstalled AI',f.p(600+c),0,system=c+1)
        f.var('X01_En' if c==0 else 'X03_En',1);f.p(600+c,1);reset(f)
        ck('mechanical-only active switch retained',f.p(600+c),1,system=c+1)
        f=fixture();f.var('X01_En' if c==0 else 'X03_En',1);stop(f,c);reset(f);f.call('CompErrAction')
        ck('reset creates no new LP alarm during ordinary startup mask',f.p(600+c),0,system=c+1)
        for mode,delay in ((0,3),(1,60)):
            f=fixture(mode=mode);f.var('X01_En' if c==0 else 'X03_En',1)
            f.var('CompRunTime',delay,c,4)
            for _ in range(100):f.call('CompErrAction')
            ck('original startup mask strict boundary retained',f.p(600+c),0,system=c+1,mode=mode)
            f.var('CompRunTime',delay+1,c,4)
            for _ in range(49):f.call('CompErrAction')
            ck('original5s confirmation not shortened',f.p(600+c),0,system=c+1,mode=mode)
            f.call('CompErrAction');ck('original5s confirmation reached',f.p(600+c),1,system=c+1,mode=mode)
    f=fixture()
    for c in (0,1):f.var('X01_En' if c==0 else 'X03_En',1);f.p(600+c,1);stop(f,c)
    reset(f);f.call('CompErrAction');ck('both LP alarms retained independently',[f.p(600),f.p(601)],[1,1])
    # Existing active high-pressure reset policy remains unchanged.
    for c in (0,1):
        for active in (0,1):
            f=fixture();f.p(606+c,1);f.var('X00_En' if c==0 else 'X02_En',active)
            reset(f);ck('high pressure reset policy preserved',f.p(606+c),active,system=c+1)


def regressions():
    import test_s02_s04_arm_20261201 as safety
    import test_s05_exhaust_index_20261201 as exhaust
    import test_fan_clock_v1261_20261202 as clock
    import test_fourway_hold_v1262_20261202 as four
    result=[]
    safety.DAY=DAY/'相关保护';safety.DAY.mkdir(exist_ok=True);exhaust.DAY=safety.DAY
    safety.IMAGES={'330':OUT/'PRODUCTION/PSC330_V10.90_PRODUCTION.axf','316':NEW}
    safety.main();result += [dict(name='S02_S04',checks=len(safety.ROWS)),dict(name='S05',checks=len(exhaust.ROWS))]
    clock.DAY=DAY/'风机计时';clock.DAY.mkdir(exist_ok=True);clock.NEW=NEW
    clock.fixture.__defaults__=(NEW,);clock.main();result.append(dict(name='fan_clock',checks=len(clock.ROWS)))
    four.DAY=DAY;four.OLD_O=PREVIOUS;four.NEW_O=NEW;four.main();result.append(dict(name='fourway',checks=len(four.ROWS)))
    return result


def main():
    q=dict(hardware_access=False,passed=False,checks=ROWS)
    try:
        tests();q['regressions']=regressions();q['passed']=True
    except BaseException:q['error']=traceback.format_exc();raise
    finally:
        q['check_count']=len(ROWS)
        (DAY/'低压复位ARM专项及回归.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print('LOW RESET CURRENT ARM PASS',len(ROWS),'checks; related',q['regressions'],flush=True)


if __name__=='__main__':main()
