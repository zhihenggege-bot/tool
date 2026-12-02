"""Old/new ARM comparisons for long fan-state timing and unchanged actions."""
import json
import traceback
from test_defrost_lifecycle_arm import Firmware
from unicorn.arm_const import UC_ARM_REG_PRIMASK,UC_ARM_REG_R1
from build_fan_clock_v1261_20261202 import OLD,OUT,DAY

NEW=OUT/'PRODUCTION/PSC316_V12.61_PRODUCTION.axf'
PREVIOUS=OLD/'PSC316_V12.60_PRODUCTION.axf'
ROWS=[]


def ck(name,actual,expected):
    row=dict(name=name,actual=actual,expected=expected,passed=actual==expected)
    ROWS.append(row);assert row['passed'],row


def fixture(image=NEW):
    f=Firmware(image);f.var('BoardAddressSet',1)
    for a,v in {165:0,166:1,179:30,180:30}.items():f.p(a,v)
    return f


def stamp(f,name,value,index=0):
    width=f.symbols[name][1]//(2 if name in ('OutdoorFanRunTick','OutdoorFanStopTick') else 1)
    f.var(name,value & ((1<<(width*8))-1),index,width)


def sequential(f,desired):
    ptr=0x20070000
    f.call('OutdoorFanApplySequential',*desired,ptr,ptr+1)
    return list(f.uc.mem_read(ptr,2))


def main():
    q=dict(hardware_access=False,checks=ROWS,passed=False)
    try:
        for name,size in [('OutdoorFanRunTick',16),('OutdoorFanStopTick',16),('OutdoorFanChangeTick',8)]:
            ck(name+' full64-bit storage',fixture().symbols[name][1],size)
        for mask in (0,1):
            for t in (0,2**32-1,2**32,2**32+12345,2**48+71):
                f=fixture();f.var('Systick_1ms',t);f.uc.reg_write(UC_ARM_REG_PRIMASK,mask)
                low=f.call('OutdoorFanNowMs');high=f.uc.reg_read(UC_ARM_REG_R1)
                ck('atomic64 snapshot',(high<<32)|low,t)
                ck('caller interrupt state preserved',f.uc.reg_read(UC_ARM_REG_PRIMASK),mask)
        for fn,name,valid,reg in [('OutdoorFanRunOk','OutdoorFanRunTick','OutdoorFanRunTickValid',179),
                ('OutdoorFanStopOk','OutdoorFanStopTick','OutdoorFanStopTickValid',180)]:
            for i in (0,1):
                for duration in (0,10,30,300):
                    for start in (100000,2**32-5000,2**32+200000):
                        for elapsed in sorted({0,max(0,duration*1000-1),duration*1000,duration*1000+1,2**32,2**32+1000,2**33+1000}):
                            f=fixture();f.p(reg,duration);stamp(f,name,start,i)
                            f.var(valid,1,i,1);f.var('Systick_1ms',start+elapsed)
                            ck(f'{fn}/ch{i}/{duration}s/start{start}/elapsed{elapsed}',f.call(fn,i),int(elapsed>=duration*1000))
            f=fixture(PREVIOUS);f.p(reg,300);stamp(f,name,100000)
            f.var(valid,1,0,1);f.var('Systick_1ms',100000+2**32)
            ck(fn+' old reproduces expired gate reopening',f.call(fn,0),0)
        for desired,physical in [((1,0),(0,0)),((0,0),(1,0)),((1,1),(1,0)),((0,0),(1,1))]:
            for origin in (100000,2**32-5000,2**32+100000):
                for elapsed in (14999,15000,15001,2**32,2**32+1000):
                    f=fixture();f.p(179,0);f.p(180,0)
                    f.p(872,physical[0]);f.p(874,physical[1])
                    for i in (0,1):f.var('OutdoorFanRunTickValid',1,i,1)
                    stamp(f,'OutdoorFanChangeTick',origin);f.var('OutdoorFanChangeTickValid',1)
                    f.var('Systick_1ms',origin+elapsed)
                    want=list(physical) if elapsed<15000 else ([1,1] if desired==(1,1) else [0,1] if physical==(1,1) else list(desired))
                    ck('sequential action full15s '+str((desired,physical,origin,elapsed)),sequential(f,desired),want)
        # New turn-on/off stamps retain high word and one action per call.
        for t in (2**32-100,2**32+100,2**48+100):
            f=fixture();f.var('Systick_1ms',t);f.p(872,1);f.p(874,1)
            f.call('OutdoorFanUpdateTimers')
            for i in (0,1):ck('actual on-edge full stamp',f.var('OutdoorFanRunTick',index=i,width=8),t)
            f.var('Systick_1ms',t+1000);f.p(872,0);f.p(874,0);f.call('OutdoorFanUpdateTimers')
            for i in (0,1):ck('actual off-edge full stamp',f.var('OutdoorFanStopTick',index=i,width=8),t+1000)
            ck('actual action full stamp',f.var('OutdoorFanChangeTick'),t+1000)
        # Compare stable short-time behavior to exact previous ARM implementation.
        for kind,fan in ((0,0),(0,1),(1,2),(1,3),(2,2),(2,4)):
            for running in ((0,0),(1,0),(1,1)):
                for elapsed in (0,9999,15000,29999,30000,300001):
                    answers=[]
                    for image in (PREVIOUS,NEW):
                        f=fixture(image);f.p(165,kind);f.p(166,fan)
                        f.p(872,running[0]);f.p(874,running[1])
                        for i in (0,1):
                            stamp(f,'OutdoorFanRunTick',100000,i);stamp(f,'OutdoorFanStopTick',100000,i)
                            f.var('OutdoorFanRunTickValid',1,i,1);f.var('OutdoorFanStopTickValid',1,i,1)
                        stamp(f,'OutdoorFanChangeTick',100000);f.var('OutdoorFanChangeTickValid',1)
                        f.var('Systick_1ms',100000+elapsed)
                        answers.append(sequential(f,(1-running[0],1-running[1])))
                    ck('six configurations unchanged '+str((kind,fan,running,elapsed)),answers[1],answers[0])
        q.update(passed=True,count=len(ROWS))
    except BaseException:q['error']=traceback.format_exc();raise
    finally:(DAY/'ARM专项.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print('FAN CLOCK ARM PASS',len(ROWS),flush=True)


if __name__=='__main__':main()
