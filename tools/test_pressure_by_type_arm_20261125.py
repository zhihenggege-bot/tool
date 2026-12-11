"""Execute production ARM code for pressure-mode/type and safety regressions."""
import json
import traceback
from test_defrost_lifecycle_arm import Firmware
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_PC,UC_ARM_REG_LR,UC_ARM_REG_R0
from build_pressure_by_type_20261125 import OUT,DAY,inventory

NEW=OUT/'PRODUCTION/PSC316_V12.57_PRODUCTION.axf'
INDOOR=OUT/'PRODUCTION/PSC330_V10.77_PRODUCTION.axf'
checks=[]


def ck(name,actual,expected):
    checks.append(dict(name=name,actual=actual,expected=expected,passed=actual==expected))
    assert actual==expected,checks[-1]


def fixture(kind=0,image=NEW):
    f=Firmware(image);f.uc.mem_map(0x22000000,0x100000);f.call('ParameterInit')
    for i in range(500):f.p(i,f.var('Parameter_def',index=i,width=2))
    f.var('Systick_1ms',20000);f.var('uc100ms',0);f.var('uc1s',0)
    if image==NEW:
        for a,v in {165:kind,166:1 if kind==0 else 2,1407:0,1408:0,38:0,105:1,25:2}.items():f.p(a,v)
        f.var('BoardAddressSet',1)
    return f


def sensor_matrix():
    for kind in range(3):
        for old in (0,1,2,99):
            f=fixture(kind);f.p(107,old);f.call('System_Real')
            ck(f'type{kind}/retained107={old}/first real scan',f.p(107),2 if kind==0 else 1)
            # Legacy command/saved setting cannot make typeII/III lose HP.
            f.p(107,2 if kind else 1);f.call('System_Real')
            ck(f'type{kind}/legacy repeated overwrite corrected',f.p(107),2 if kind==0 else 1)
        for mask in range(16):
            f=fixture(kind);f.call('System_Real');f.var('uc100ms',1)
            for ch in range(4):f.var('SensorStatus',int(bool(mask&(1<<ch))),ch,1)
            for _ in range(49):f.call('SensorErrAction')
            ck(f'type{kind}/mask{mask}/before5s',[f.p(a) for a in range(608,612)],[0]*4)
            f.call('SensorErrAction')
            want=[int(bool(mask&(1<<ch))) if kind or ch>=2 else 0 for ch in range(4)]
            ck(f'type{kind}/mask{mask}/confirmed probes',[f.p(a) for a in range(608,612)],want)
            f.call('ErrorProcess')
            ck(f'type{kind}/mask{mask}/system fault scope',
                [f.var('SysLevelFault',index=c,width=1) for c in range(2)],
                [int(bool(want[0] or want[2])),int(bool(want[1] or want[3]))])
            for ch in range(4):f.var('SensorStatus',0,ch,1)
            f.call('SensorErrAction')
            ck(f'type{kind}/mask{mask}/healthy auto clear',[f.p(a) for a in range(608,612)],[0]*4)


def switches_and_temperatures():
    for kind in range(3):
        for circuit,raw in enumerate(('X_00','X_02')):
            f=fixture(kind);f.call('System_Real')
            for c in (0,1):f.var('Comp',1,index=c,width=1)
            f.var(raw,1);f.call('CompErrAction')
            ck(f'type{kind}/HP switch{circuit+1}/same-scan command drop',
                [f.var('Comp',index=c,width=1) for c in (0,1)],
                [int(c!=circuit) for c in (0,1)])
            ck(f'type{kind}/HP switch{circuit+1}/fault scope',
                [f.p(606),f.p(607)],[int(c==circuit) for c in (0,1)])
        f=fixture(kind);f.call('System_Real');f.var('uc100ms',1)
        for name in ('X_00','X_02'):f.var(name,1)
        f.call('CompErrAction')
        ck(f'type{kind}/HP mechanical switches immediate',[f.p(606),f.p(607)],[1,1])
        f=fixture(kind);f.call('System_Real');f.var('uc100ms',1)
        # Analog overpressure requires healthy HP probes. System_Real with
        # unmapped fixture ADC values otherwise marks those inputs invalid.
        for ch in (0,1):f.var('SensorStatus',0,index=ch,width=1)
        # Exercise the existing configurable threshold explicitly, rather than
        # assuming the legacy factory table uses the specification's38bar.
        f.p(56,3800);f.p(1443,3900);f.p(1445,3900)
        for _ in range(19):f.call('CompErrAction')
        ck(f'type{kind}/HP analog before2s',[f.p(606),f.p(607)],[0,0])
        f.call('CompErrAction')
        ck(f'type{kind}/HP analog at2s',[f.p(606),f.p(607)],[int(kind!=0)]*2)
        f=fixture(kind);f.call('System_Real');f.var('uc100ms',1)
        for c in range(2):
            f.var('CompRunTime',10000,index=c,width=4);f.var('EnableCheckLow',1,index=c,width=4)
        f.p(1444,0);f.p(1446,0)
        for _ in range(49):f.call('CompErrAction')
        ck(f'type{kind}/LP before5s',[f.p(600),f.p(601)],[0,0])
        f.call('CompErrAction')
        ck(f'type{kind}/LP at5s',[f.p(600),f.p(601)],[1,1])
        # Exact existing fin/PT selection; no new fan thresholds or timer code.
        f=fixture(kind);f.call('System_Real');f.p(1443,1500);f.p(1445,2000);f.p(1431,123);f.p(1432,234)
        a,b=0x20060000,0x20060004;f.call('OutdoorCondTemps',a,b)
        actual=[f.read(a),f.read(b)]
        want=[123,234] if kind==0 else [f.call('OutdoorPTTempFromPressure',1500),f.call('OutdoorPTTempFromPressure',2000)]
        ck(f'type{kind}/condensation source',actual,want)
    f=fixture(2);f.call('System_Real');f.var('uc100ms',1)
    for ch in range(4):f.var('SensorStatus',1,index=ch,width=1)
    for _ in range(50):f.call('SensorErrAction')
    ck('II/III alarms before change',[f.p(a) for a in range(608,612)],[1]*4)
    f.p(165,0);f.call('System_Real');f.call('SensorErrAction')
    ck('change III toI clears only unfitted HP',[f.p(a) for a in range(608,612)],[0,0,1,1])
    for kind in (1,2,0,2,1,0):
        f.p(165,kind);f.call('System_Real');ck(f'transition ->type{kind}',f.p(107),2 if kind==0 else 1)


def master():
    f=fixture(image=INDOOR)
    ck('330 factory107',f.var('Parameter_def',index=107,width=2),2)
    for shared in (0,1):
        for kind in (0,1,2,0):
            f.var('PSC316SetValid',1,index=0,width=1);f.var('PSC316SetMirror',kind,index=0,width=2)
            f.p(1319,shared);f.call('PSC316SharedMirrorFromUnit1')
            ck(f'330 shared{shared}/unit1type{kind}/107 display',f.p(107),2 if kind==0 else 1)
    # Capture actual generated UART frames, stubbing peripheral transactions only.
    f=fixture(image=INDOOR);f.p(214,3);f.var('BoardAddressSet',0);f.var('Systick_1ms',0)
    overrides={'PSC316BusMaySend':1,'UART5Init':0,'StartUart5SendData':0}
    stub={f.symbols[n][0]&~1:r for n,r in overrides.items()}
    def hook(uc,addr,size,data):
        if addr in stub:
            uc.reg_write(UC_ARM_REG_R0,stub[addr]);uc.reg_write(UC_ARM_REG_PC,uc.reg_read(UC_ARM_REG_LR))
    f.uc.hook_add(UC_HOOK_CODE,hook)
    found=[]
    for _ in range(120):
        f.call('ModuleSendData')
        buf=bytes(f.uc.mem_read(f.symbols['ucUart5Buff'][0],160))
        if buf[0]==254 and buf[1]==16:
            addr=int.from_bytes(buf[2:4],'big');n=int.from_bytes(buf[4:6],'big')
            ck(f'broadcast {addr}/{n} excludes107',not(addr<=107<addr+n),True)
            if addr==81:found.append(n)
    ck('master broadcast81 preserves81..106 only',sorted(set(found)),[26])


def adjacent():
    # Existing ambient timing boundaries and DI latches on newly built images.
    import test_cooling_ambient_v1256_arm_20261123 as ambient
    ambient.NEW=NEW;ambient.boundaries()
    ck('cooling ambient boundaries on new316',all(x['passed'] for x in ambient.CHECKS),True)
    import test_di_faults_v1076_arm_20261124 as di
    di.NEW=INDOOR
    # Main also validates old-output equivalence:107 default is intentionally
    # different, so run the polarity/latch core separately below instead.
    for ch,pol,var,addr in di.DI:
        for polarity in (0,1):
            f=di.board(image=INDOOR);f.p(pol,polarity);f.var('uc100ms',1)
            f.var('input',polarity,index=ch,width=1)
            for _ in range(31):f.call('DI_Points_Process');f.call('BoardErrAction')
            ck(f'330 unchanged DI{ch}/polarity{polarity}',f.p(addr),1)
    return len(ambient.CHECKS)


def main():
    result=dict(passed=False,hardware_access=False,checks=checks)
    try:
        assert inventory()==json.loads((OUT/'source_after.json').read_text('utf8'))
        f=fixture();ck('316 factory107',f.var('Parameter_def',index=107,width=2),2)
        sensor_matrix();switches_and_temperatures();master()
        result['adjacent_ambient_checks']=adjacent();result['passed']=True
    except BaseException:result['error']=traceback.format_exc();raise
    finally:(DAY/'ARM_regression.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    print('ARM PRESSURE BY TYPE PASS',len(checks),'checks;',result['adjacent_ambient_checks'],'ambient checks')


if __name__=='__main__':main()
