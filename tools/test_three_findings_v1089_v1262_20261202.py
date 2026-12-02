"""Execute original and fixed ARM images offline; never connects to hardware."""
import hashlib
import json
import traceback
from pathlib import Path
from test_defrost_lifecycle_arm import Firmware
from unicorn import UC_HOOK_CODE,UC_HOOK_MEM_READ
from unicorn.arm_const import UC_ARM_REG_PC,UC_ARM_REG_LR,UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_PRIMASK
from build_three_findings_v1089_v1262_20261202 import R,OUT,DAY

NEW_O=OUT/'PRODUCTION/PSC316_V12.62_PRODUCTION.axf'
NEW_I=OUT/'PRODUCTION/PSC330_V10.89_PRODUCTION.axf'
OLD_O=R/'.codex-tmp/fan_clock_v1261_20261202/PRODUCTION/PSC316_V12.61_PRODUCTION.axf'
OLD_I=R/'.codex-tmp/optional_ntc_v1088_20261202/PRODUCTION/PSC330_V10.88_PRODUCTION.axf'
ROWS=[]
DETAIL=[]


def ck(name,actual,expected):
    row=dict(name=name,actual=actual,expected=expected,passed=actual==expected)
    ROWS.append(row)
    assert row['passed'],row


def fan_fixture(image,ambient=265,coil=95,second_runtime=1000):
    f=Firmware(image);f.var('BoardAddressSet',1)
    for a,v in {1:0,107:2,165:0,166:1,172:300,173:150,179:30,180:30,181:60,
                1400:1,1422:ambient,1431:coil,1432:coil}.items():f.p(a,v)
    for n,v in [('OutdoorFanLastWorkMode',0),('OutdoorFanLastUnitType',0),
                ('OutdoorFanLastType',1),('OutdoorFanLastPressureMode',2)]:f.var(n,v)
    f.var('OutdoorFanTotalRun',second_runtime,1,4)
    return f


def fan_scan(f,now,uc1s,running=True):
    f.var('Systick_1ms',100000+now);f.var('uc1s',uc1s)
    f.var('Comp',int(running),0,1);f.var('output',int(running),0,1)
    f.call('OutdoorBoardFanControl')
    for c,a in [(2,872),(3,874)]:f.var('output',f.p(a),c,1)
    return [f.p(872),f.p(874)]


def fan_case(image,start,ambient,coil,runtime=1000,drop_at=None):
    f=fan_fixture(image,ambient,coil,runtime);edges=[];last=None
    for now in range(0,100001,100):
        if drop_at is not None and now>=drop_at:
            f.p(1422,200);f.p(1431,95);f.p(1432,95)
        fans=fan_scan(f,now,int(now%1000==0),now>=start)
        if fans!=last:
            edges.append(dict(ms=now,fans=fans,high=f.var('OutdoorTypeIHighStage'),
                environment_count=f.var('OutdoorTypeIEnvHighCount'),hold=f.var('OutdoorFanHandoverHold')))
            last=fans
    return edges


def test_fan():
    # Coil debounce is5s, shorter than minrun30s: the old handover loss
    # is masked by minimum run; environment debounce30s exposes the drop.
    for phase in range(0,1000,100):
        for label,ambient,coil in [('environment',265,95),('coil',200,460)]:
            start=17000+phase
            old=fan_case(OLD_O,start,ambient,coil)
            fixed=fan_case(NEW_O,start,ambient,coil)
            reduced=lambda e:any(x['ms']>start and sum(x['fans'])<2 for x in e)
            ck(f'F01 {label} phase{phase}: old fault phase dependency',reduced(old),label=='environment' and phase!=0)
            ck(f'F01 {label} phase{phase}: fixed no poststart drop',reduced(fixed),False)
            ck('F01 initial two-fan start order unchanged',fixed[:2],old[:2])
            DETAIL.append(dict(case='F01',condition=label,phase=phase,old=old,fixed=fixed))
    for runtime in (0,1000):
        e=fan_case(NEW_O,17700,265,95,runtime)
        ck('F01 equal-hours selection does not reintroduce drop',any(x['ms']>17700 and sum(x['fans'])<2 for x in e),False)
    for ambient,coil in [(265,95),(200,460)]:
        e=fan_case(NEW_O,17700,ambient,coil,drop_at=20000)
        ck('F01 false high condition releases handover',any(x['ms']>20000 and sum(x['fans'])==1 for x in e),True)
        DETAIL.append(dict(case='F01 condition removed',ambient=ambient,coil=coil,edges=e))
    # At equal thresholds, there is no high condition and no new high stage.
    for ambient,coil in [(250,95),(200,450),(200,95)]:
        f=fan_fixture(NEW_O,ambient,coil)
        for now in range(0,10001,100):fan_scan(f,now,int(now%1000==0))
        ck('F01 strict equality does not start second fan',[f.p(872),f.p(874)],[1,0])
    # A fresh running-state controller must still qualify30s /5s. The repair
    # only retains fans already started by preparation; it never bypasses debounce.
    for label,ambient,coil,hold in [('environment',265,95,30),('coil',200,460,5)]:
        f=fan_fixture(NEW_O,ambient,coil);f.var('OutdoorPrestartWasActive',0)
        f.p(872,1);f.var('output',1,2,1)
        for sec in range(1,hold):
            fan_scan(f,sec*1000,1)
            ck('F01 '+label+' normal debounce before boundary',f.var('OutdoorTypeIHighStage'),0)
        fan_scan(f,hold*1000,1)
        ck('F01 '+label+' normal debounce at boundary',f.var('OutdoorTypeIHighStage'),1)
        # The unchanged15s sequential gate may outlast the coil5s debounce.
        for sec in range(hold+1,max(hold,30)+1):fan_scan(f,sec*1000,1)
        ck('F01 '+label+' second fan after debounce and sequential gates',[f.p(872),f.p(874)],[1,1])


def module_fixture(image=NEW_O,delay=30):
    f=Firmware(image);f.var('BoardAddressSet',1)
    for a,v in {1:1,41:delay,193:delay,1400:1,1403:1,45:15,99:1,82:0}.items():f.p(a,v)
    for c in (0,1):f.var('Comp',1,c,1);f.var('output',1,c,1)
    f.var('output',1,2,1)
    return f


def module_scan(f,now,pulse=0):
    f.var('Systick_1ms',now);f.var('uc1s',pulse);f.call('ModuleCompAction')
    return [f.var('Four',index=c,width=1) for c in (0,1)]


def test_fourway():
    for delay in (20,30,60,120):
        for origin in (100000,100001,100300,100999,2**32-5000,2**32+123,2**48+123):
            f=module_fixture(delay=delay)
            ck('F03 actual start captures both timers',module_scan(f,origin,1),[0,0])
            # Many global pulses must not make the delay advance ahead of time.
            for delta in (1,999,1000,delay*1000-1):
                ck(f'F03 delay{delay}/origin{origin}/elapsed{delta}',module_scan(f,origin+delta,1),[0,0])
            ck(f'F03 delay{delay} exact boundary',module_scan(f,origin+delay*1000),[1,1])
            ck('F03 holds energized beyond boundary',module_scan(f,origin+delay*1000+100),[1,1])
    # Compare old premature pulse counting to exact new elapsed timing.
    for phase in (0,100,300,500,900):
        times=[]
        for image in (OLD_O,NEW_O):
            f=module_fixture(image);start=100000+phase
            module_scan(f,start,int(phase==0));on=None
            for now in range(((start//1000)+1)*1000,start+31001,1000):
                if module_scan(f,now,1)[0]:on=now-start;break
            times.append(on)
        ck('F03 old pulse count reproduces early boundary',times[0]<30000,True)
        ck('F03 fixed only allows full delay',times[1]>=30000,True)
        DETAIL.append(dict(case='F03 phase comparison',phase=phase,old_ms=times[0],fixed_first_scan_ms=times[1]))
    # Each actual compressor starts its own clock, not the shared request.
    f=module_fixture();f.var('output',0,1,1)
    module_scan(f,100000);f.var('output',1,1,1);module_scan(f,110000)
    ck('F03 staggered independent channel1 boundary',module_scan(f,130000),[1,0])
    ck('F03 staggered channel2 before boundary',module_scan(f,139999),[1,0])
    ck('F03 staggered channel2 exact boundary',module_scan(f,140000),[1,1])
    # Normal stop, cooling transition and defrost reset the original start delay.
    for label,reset in [('actual stop',lambda f:f.var('output',0,0,1)),
                        ('cooling',lambda f:f.p(1,0)),
                        ('defrost',lambda f:f.field(False,1,'CompWorkMode',0,2))]:
        f=module_fixture();module_scan(f,100000);module_scan(f,130000)
        reset(f);module_scan(f,131000)
        ck('F03 '+label+' clears fourway request',f.var('Four',index=0,width=1),0)
        f.p(1,1);f.field(False,1,'CompWorkMode',0,0);f.var('output',1,0,1)
        module_scan(f,150000)
        ck('F03 '+label+' new startup cannot reuse timer',module_scan(f,179999)[0],0)
        ck('F03 '+label+' full timer completes',module_scan(f,180000)[0],1)
    # Reader preserves original interrupt state and masks both32-bit reads.
    for initial_mask in (0,1):
        f=module_fixture();events=[];a=f.symbols['Systick_1ms'][0]
        def read(uc,access,addr,size,value,_):
            events.append(dict(address=addr,size=size,primask=uc.reg_read(UC_ARM_REG_PRIMASK)))
        f.uc.hook_add(UC_HOOK_MEM_READ,read,begin=a,end=a+7)
        f.var('Systick_1ms',2**48+123);f.uc.reg_write(UC_ARM_REG_PRIMASK,initial_mask)
        f.call('ModuleFourWayNowMs')
        ck('F03 atomic clock read masks all loads',bool(events) and all(x['primask']==1 for x in events),True)
        ck('F03 atomic clock restores caller mask',f.uc.reg_read(UC_ARM_REG_PRIMASK),initial_mask)


def storage_fixture(image=NEW_I):
    f=Firmware(image);f.uc.mem_map(0x22000000,0x100000);f.call('ParameterInit')
    f.uc.mem_write(f.symbols['Old_Parameter'][0],bytes(f.uc.mem_read(f.symbols['Parameter'][0],1000)))
    storage={};io=[];failed={'write':False,'read':False,'corrupt':False}
    w=f.symbols['CI2C_WriteByte'][0]&~1;r=f.symbols['CI2C_ReadByte'][0]&~1
    def hook(uc,pc,size,_):
        if pc==w:
            v=uc.reg_read(UC_ARM_REG_R0)&255;index=uc.reg_read(UC_ARM_REG_R1)
            io.append(dict(op='write',index=index,value=v))
            if not failed['write']:storage[index]=v
            ret=int(not failed['write'])
        elif pc==r:
            ptr=uc.reg_read(UC_ARM_REG_R0);n=uc.reg_read(UC_ARM_REG_R1);index=uc.reg_read(UC_ARM_REG_R2)
            data=bytes(storage.get(index+i,0) for i in range(n))
            if failed['corrupt']:data=bytes([data[0]^1])+data[1:]
            uc.mem_write(ptr,data);io.append(dict(op='read',index=index,count=n));ret=int(not failed['read'])
        else:return
        uc.reg_write(UC_ARM_REG_R0,ret);uc.reg_write(UC_ARM_REG_PC,uc.reg_read(UC_ARM_REG_LR))
    f.uc.hook_add(UC_HOOK_CODE,hook)
    return f,io,failed


def test_storage():
    # Isolated119 changes never enter EEPROM or roll back, all0..8 and shadows.
    for count in range(9):
        for shadow in (0,2,8):
            for state in (0,1,2,3):
                f,io,_=storage_fixture();f.p(119,count);f.var('Old_Parameter',shadow,119,2)
                f.var('IndoorParameterSaveIndex',119);f.var('IndoorParameterSaveState',state)
                f.call('WriteParamaterEEprom')
                ck(f'F02 count{count}/shadow{shadow}/state{state} stable',f.p(119),count)
                ck('F02119 causes no EEPROM I/O',io,[])
                ck('F02119 never retained as save job',f.var('IndoorParameterSaveState'),0)
                ck('F02 reserved saved shadow untouched',f.var('Old_Parameter',index=119,width=2),shadow)
    for count in (3,4,8):
        values=[]
        for image in (OLD_I,NEW_I):
            f,io,_=storage_fixture(image);f.p(119,count);f.var('Old_Parameter',2,119,2)
            f.var('IndoorParameterSaveIndex',119);f.var('IndoorParameterSaveState',1)
            f.call('WriteParamaterEEprom');values.append(f.p(119))
        ck('F02 original rollback / fixed stable comparison',values,[2,count])
    # Normal setting save, verify-failure rollback and command changes remain
    # exactly as before while actual count changes during each write stage.
    for fail in ('none','write','read','corrupt'):
        for changed_during_write in (False,True):
            f,io,failed=storage_fixture();original=f.p(160)
            f.p(160,260);f.p(119,4);f.var('Old_Parameter',2,119,2)
            if fail!='none':failed[fail]=True
            f.call('WriteParamaterEEprom')
            ck('F02 scanner skips119 and selects real setting',f.var('IndoorParameterSaveIndex'),160)
            f.call('WriteParamaterEEprom')
            if changed_during_write:f.p(160,270)
            f.p(119,3);f.var('Systick_1ms',8);f.call('WriteParamaterEEprom')
            f.p(119,4);f.var('Systick_1ms',16);f.call('WriteParamaterEEprom')
            expected=270 if changed_during_write else (260 if fail=='none' else original)
            ck('F02 ordinary settings save/rollback retained',f.p(160),expected)
            ck('F02 ordinary setting transaction leaves119 intact',f.p(119),4)
            ck('F02 EEPROM accesses remain in160 slot',all(x['index'] in (336,337) for x in io),True)
            ck('F02 real storage error reporting retained',f.var('CPURomWriteError'),0 if fail=='none' else 160)
    # Integration: status feedback drives0..8; original stale saved2 cannot
    # alter the live count, and existing Z0 logic reads the same live result.
    for n in range(9):
        f,_,_=storage_fixture();f.p(214,5)
        for u in range(1,5):
            for c in (0,1):
                f.p(250+2*(u-1)+c,1);f.field(False,u,'CompStatus',c,2 if 2*(u-1)+c<n else 0)
        f.var('Old_Parameter',2,119,2);f.call('IndoorRefreshRunningCompNum')
        ck('F02 actual feedback count matches status',f.p(119),n)
        f.var('IndoorParameterSaveState',1);f.var('IndoorParameterSaveIndex',119)
        f.call('WriteParamaterEEprom')
        ck('F02 real count retained across storage call',f.p(119),n)


def main():
    q=dict(hardware_access=False,flashed=False,passed=False,checks=ROWS,details=DETAIL,
           images={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (OLD_I,OLD_O,NEW_I,NEW_O)})
    try:
        test_fan();test_fourway();test_storage();q.update(passed=True,count=len(ROWS))
    except BaseException:q['error']=traceback.format_exc();raise
    finally:(DAY/'三项修复ARM专项.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print('THREE FINDINGS CURRENT ARM PASS',len(ROWS),flush=True)


if __name__=='__main__':main()
