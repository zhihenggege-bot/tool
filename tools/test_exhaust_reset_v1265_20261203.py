"""Old/new exact ARM manual exhaust-reset and unchanged protection regressions."""
import json
import traceback
from test_defrost_lifecycle_arm import Firmware
from audit_dx_safety_arm_20261130 import defaults
from build_exhaust_reset_v1265_20261203 import OUT,OLD,DAY,R
import test_lp_reset_v1264_20261203 as lp

NEW=OUT/'PRODUCTION/PSC316_V12.65_PRODUCTION.axf'
PREVIOUS=OLD/'PSC316_V12.64_PRODUCTION.axf'
ROWS=[]


def ck(label,got,expected,**ctx):
    row=dict(label=label,actual=got,expected=expected,passed=got==expected,**ctx)
    ROWS.append(row);assert row['passed'],row


def fixture(image=NEW):
    f=lp.fixture(image)
    for a,v in {28:1100,29:900,99:1,152:0,153:0,1433:250,1434:250}.items():f.p(a,v)
    return f


def trip(f,c):
    f.p(1433+c,1200)
    for _ in range(21):f.call('UnitTempErr')
    assert f.p(602+c)==1


def reset(f):f.p(1402,1);f.call('ErrorReset')


def focused():
    for c in (0,1):
        for image,fixed in ((PREVIOUS,False),(NEW,True)):
            f=fixture(image);trip(f,c);f.p(1433+c,850)
            for _ in range(1500):f.call('UnitTempErr')
            ck('cooling150s without reset',f.p(602+c),int(fixed),system=c+1,fixed=fixed)
        for recovery in (899,900,901,1000,1100,1350,9999):
            f=fixture();trip(f,c);f.p(1433+c,recovery);reset(f);f.call('UnitTempErr')
            ck('reset only at/below valid recovery',f.p(602+c),int(recovery>900),system=c+1,temperature=recovery)
        for cause in ('raw_fault','confirmed_fault','both'):
            f=fixture();trip(f,c);f.p(1433+c,850)
            if cause in ('raw_fault','both'):f.var('SensorStatus',1,9+c,1)
            if cause in ('confirmed_fault','both'):f.var('SensorErr',1,9+c,1)
            reset(f);ck('invalid probe cannot reset high exhaust',f.p(602+c),1,system=c+1,cause=cause)
            # Reset clears generic probe count; raw invalid status still blocks.
            f.var('SensorStatus',0,9+c,1);f.var('SensorErr',0,9+c,1)
            for _ in range(1500):f.call('UnitTempErr')
            ck('probe recovery alone cannot reset high exhaust',f.p(602+c),1,system=c+1,cause=cause)
            reset(f);ck('fresh reset after valid cool probe succeeds',f.p(602+c),0,system=c+1,cause=cause)
        f=fixture();trip(f,c)
        for _ in range(3):reset(f);f.call('UnitTempErr')
        ck('repeated hot reset retains alarm',f.p(602+c),1,system=c+1)
        f.p(1433+c,850)
        for _ in range(1500):f.call('UnitTempErr')
        ck('earlier hot reset does not authorize subsequent cool clear',f.p(602+c),1,system=c+1)
        f.var('ErrFlag',0,c+2,1);f.call('UnitTempErr')
        ck('not dependent on old three-event latch',f.p(602+c),1,system=c+1)
        for j in (0,1):f.var('Comp',1,j,1)
        f.call('ErrorProcess')
        ck('matching compressor off healthy partner retained',[f.var('Comp',index=j,width=1) for j in (0,1)],[int(j!=c) for j in (0,1)],system=c+1)
        reset(f);f.call('UnitTempErr');ck('cool valid manual reset clears',f.p(602+c),0,system=c+1)
        # Original strict confirmation boundary preserved.
        f=fixture();f.p(1433+c,1100)
        for _ in range(20):f.call('UnitTempErr')
        ck('existing2s boundary remains untripped',f.p(602+c),0,system=c+1)
        f.call('UnitTempErr');ck('existing next100ms trip retained',f.p(602+c),1,system=c+1)
    f=fixture();trip(f,0);trip(f,1);f.call('ErrorProcess')
    ck('both high exhaust faults stop outdoor unit',f.var('UnitLevelFault'),1)
    f.p(1433,850);f.p(1434,1200);reset(f);f.call('UnitTempErr')
    ck('reset clears only recovered system',[f.p(602),f.p(603)],[0,1])
    f.p(1434,850);f.call('UnitTempErr');ck('other system needs own eligible manual reset',f.p(603),1)
    reset(f);f.call('UnitTempErr');ck('both restored after valid manual reset',[f.p(602),f.p(603)],[0,0])


def regressions():
    result=[]
    lp.NEW=NEW;lp.fixture.__defaults__=(NEW,1,2);lp.tests()
    result.append(dict(name='LP_reset_and_high_pressure',count=len(lp.ROWS)))
    import test_s02_s04_arm_20261201 as safety
    safety.IMAGES={'330':OUT/'PRODUCTION/PSC330_V10.90_PRODUCTION.axf','316':NEW}
    safety.pressure();safety.indoor();safety.defrost()
    result.append(dict(name='S02_S04',count=len(safety.ROWS)))
    # Preserve historical test and results; adapt only its explicitly changed
    # after-cooling expectation for the new manual-reset specification.
    src=(R/'tools/test_s05_exhaust_index_20261201.py').read_text('utf8')
    a="check('existing recovery allowed', f.p(602 + comp), 0, image=image, comp=comp + 1)"
    b="check('manual recovery policy', f.p(602 + comp), int(image == 'after'), image=image, comp=comp + 1)"
    assert a in src
    ns={'__name__':'exhaust_rebound','__file__':str(R/'tools/test_s05_exhaust_index_20261201.py')}
    exec(compile(src.replace(a,b),ns['__file__'],'exec'),ns)
    ns['IMAGES']['after']=NEW;ns['main']()
    result.append(dict(name='S05_exhaust_gate_manual_policy',count=len(ns['ROWS'])))
    import test_fan_clock_v1261_20261202 as clock
    clock.DAY=DAY;clock.NEW=NEW;clock.fixture.__defaults__=(NEW,);clock.main()
    result.append(dict(name='fan_clock',count=len(clock.ROWS)))
    import test_fourway_hold_v1262_20261202 as four
    four.DAY=DAY;four.NEW_O=NEW;four.OLD_O=PREVIOUS;four.main()
    result.append(dict(name='fourway',count=len(four.ROWS)))
    return result


def main():
    q=dict(hardware_access=False,passed=False,checks=ROWS)
    try:focused();q['regressions']=regressions();q['passed']=True
    except BaseException:q['error']=traceback.format_exc();raise
    finally:
        q['count']=len(ROWS)+sum(r['count'] for r in q.get('regressions',[]))
        (DAY/'排气高温人工复位ARM专项及回归.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print('V12.65 EXHAUST MANUAL RESET ARM PASS',q['count'],flush=True)


if __name__=='__main__':main()
