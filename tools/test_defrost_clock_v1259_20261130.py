"""Execute real V12.58/V12.59 ARM code; isolated RAM fixtures, no hardware."""
import json
from build_defrost_clock_v1259_20261130 import OUT,OLD,DAY
from test_defrost_lifecycle_arm import Firmware

ROWS=[]
def ck(name,actual,expected):
    r=dict(name=name,actual=actual,expected=expected,passed=actual==expected);ROWS.append(r)
    assert r['passed'],r

def fixture(old=False,running=(1,1),ambient=50):
    f=Firmware((OLD if old else OUT/'PRODUCTION')/('PSC316_V12.58_PRODUCTION.axf' if old else 'PSC316_V12.59_PRODUCTION.axf'))
    f.var('BoardAddressSet',1)
    for a,v in {1:1,107:2,165:0,167:0,168:0,169:0,182:150,183:20,184:2,
        185:5,186:-20,187:100,188:15,189:15,190:400,191:2,192:3,1422:ambient}.items():f.p(a,v)
    for i,v in enumerate(running):
        f.var('output',v,i,1);f.var('Comp',v,i,1);f.var('CompRunTime',2000,i,4)
        f.var('DefGapCount',5000,i,4);f.var('FinTemp',100,i,2)
    return f

def step(f,t,pulse=0):
    f.var('Systick_1ms',t);f.var('uc1s',pulse);f.call('DefrostProcess')

def enter(f,t=100000,kind='manual'):
    if kind=='normal':
        for i in range(2):f.var('FinTemp',-250,i,2)
        f.var('Systick_1ms',t-60000);f.var('uc1s',0);f.call('DefEnable')
    if kind=='timed':
        f.p(617,1);f.p(800,1);f.var('output',0,0,1);f.var('Comp',0,0,1)
    if kind=='manual':f.p(1410,1)
    f.p(1409,1);step(f,t)
    assert f.var('PSC316DefrostState')==1,(kind,f.var('PSC316DefrostState'))

def main():
    old=[]
    for seconds in (120,180,240):
        for phase in (1,100,500,999):
            f=fixture(old=True,ambient=-10 if seconds==180 else 50);f.p(191,seconds//60)
            enter(f)
            for n in range(seconds):step(f,100000+phase+1000*n,1)
            old.append(dict(seconds=seconds,phase_ms=phase,exit_ms=phase+1000*(seconds-1),state=f.var('PSC316DefrostState')))
            ck('old phase reproduction '+str((seconds,phase)),f.var('PSC316DefrostState'),2)
    # Common duration logic reached through actual normal/manual/degraded gates.
    for kind in ('normal','manual','timed'):
        for ambient,minutes,seconds in ((50,2,120),(-10,3,180),(50,4,240),(50,8,480),(70,2,60)):
            if kind!='timed' and seconds==60:continue
            for phase in (1,100,500,999):
                f=fixture(ambient=ambient);f.p(191,minutes);f.p(192,minutes);f.p(184,minutes)
                enter(f,kind=kind)
                for n in range(seconds):step(f,100000+phase+1000*n,1)
                tag=str((kind,ambient,minutes,phase))
                ck('no early exit '+tag,f.var('PSC316DefrostState'),1)
                step(f,100000+seconds*1000-1)
                ck('last millisecond '+tag,[f.var('Comp',index=i,width=1) for i in range(2)],[0,1] if kind=='timed' else [1,1])
                step(f,100000+seconds*1000)
                ck('full deadline '+tag,f.var('PSC316DefrostState'),2)
                ck('published runtime '+tag,[f.var('PSC316DefrostRunTime',index=i,width=4) for i in range(2)],[0,seconds] if kind=='timed' else [seconds,seconds])
    # Partner request is never issued before a full30s from observed actual ON.
    for running in ((1,0),(0,1)):
        for phase in (1,500,999):
            f=fixture(running=running);enter(f)
            stopped=running.index(0)
            for n in range(30):step(f,100000+phase+1000*n,1)
            ck('partner phase '+str((running,phase)),f.var('Comp',index=stopped,width=1),0)
            step(f,129999);ck('partner29999 '+str(running),f.var('Comp',index=stopped,width=1),0)
            step(f,130000);ck('partner30000 '+str(running),f.var('Comp',index=stopped,width=1),1)
            f.var('output',1,stopped,1);step(f,130010)
            step(f,220000)
            ck('independent first timeout '+str(running),[f.var('Comp',index=i,width=1) for i in range(2)],list(reversed(running)))
            step(f,250009);ck('partner own last millisecond '+str(running),f.var('Comp',index=stopped,width=1),1)
            step(f,250010);ck('partner own full deadline '+str(running),f.var('PSC316DefrostState'),2)
    # Actual output OFF does not use up the remaining duration.
    f=fixture();enter(f);step(f,110000)
    f.var('output',0,0,1);step(f,110001);step(f,210001)
    f.var('output',1,0,1);step(f,210002);step(f,320001)
    ck('paused output not timed out',f.var('Comp',index=0,width=1),1)
    step(f,320002);ck('paused output consumes only full ON duration',f.var('Comp',index=0,width=1),0)
    # Existing independent early exits must beat the duration deadline.
    for cause in ('temperature','manual','HP','fault','disable'):
        for i in range(2):
            f=fixture();enter(f)
            if cause=='temperature':f.var('FinTemp',400,i,2)
            elif cause=='manual':f.p(1410+i,2)
            elif cause=='HP':f.var('X_00' if i==0 else 'X_02',1)
            elif cause=='fault':f.p(800+i,1)
            else:f.p(152+i,1) # Output gate's derived compressor-disable value.
            step(f,100001)
            ck('early exit '+str((cause,i)),[f.var('Comp',index=j,width=1) for j in range(2)],[int(j!=i) for j in range(2)])
    # Recovery begins from actual OFF, requires complete60s, and clears clocks.
    f=fixture();enter(f);step(f,220000)
    step(f,230000);ck('recovery blocked while DO ON',f.var('PSC316DefrostRecoveryTiming'),0)
    for i in range(2):f.var('output',0,i,1)
    step(f,230001);step(f,290000);ck('recovery59999',f.var('PSC316DefrostState'),2)
    step(f,290001);ck('recovery60000',f.var('PSC316DefrostState'),0)
    ck('clock cleanup',[f.var('PSC316DefrostRunMs',index=i,width=4) for i in range(2)],[0,0])
    for i in range(2):f.var('output',1,i,1);f.var('Comp',1,i,1)
    enter(f,300000);step(f,419999);ck('fresh entry no stale time',f.var('PSC316DefrostState'),1)
    step(f,420000);ck('fresh entry deadline',f.var('PSC316DefrostState'),2)
    # Full normal-entry condition holds, independently established other gate.
    audit=[]
    for which,seconds in (('ambient',60),('fin',30)):
        f=fixture();f.var('FinTemp',-250,0,2);f.var('FinTemp',100,1,2)
        if which=='ambient':f.p(1422,150)
        else:f.var('FinTemp',100,0,2)
        f.var('Systick_1ms',40000);f.var('uc1s',0);f.call('DefEnable')
        if which=='ambient':f.p(1422,50)
        else:f.var('FinTemp',-250,0,2)
        f.var('uc1s',0);f.var('Systick_1ms',100000);f.call('DefEnable')
        for n in range(seconds):
            f.var('Systick_1ms',100001+n*1000);f.var('uc1s',1);f.call('DefEnable')
        ck(which+' first global pulses insufficient',f.var('DefComp0',index=0,width=4),0)
        f.var('Systick_1ms',100000+seconds*1000-1);f.var('uc1s',0);f.call('DefEnable')
        ck(which+' hold deadline minus1',f.var('DefComp0',index=0,width=4),0)
        f.var('Systick_1ms',100000+seconds*1000);f.call('DefEnable')
        ck(which+' full hold deadline',f.var('DefComp0',index=0,width=4),1)
        f.var('DefComp0',0,0,4)
        if which=='ambient':f.p(1422,100)
        else:f.var('FinTemp',-20,0,2)
        f.var('Systick_1ms',200000);f.call('DefEnable')
        name='NormalEnvLowCount' if which=='ambient' else 'FinLowCount'
        ck(which+' condition interrupted clears hold',f.var(name,index=0,width=4),0)
        if which=='ambient':f.p(1422,50)
        else:f.var('FinTemp',-250,0,2)
        f.var('Systick_1ms',200001);f.call('DefEnable')
        f.var('Systick_1ms',200000+seconds*1000);f.call('DefEnable')
        ck(which+' restarted hold still incomplete',f.var('DefComp0',index=0,width=4),0)
        f.var('Systick_1ms',200001+seconds*1000);f.call('DefEnable')
        ck(which+' restarted full hold complete',f.var('DefComp0',index=0,width=4),1)
        audit.append(dict(condition=which,required_ms=seconds*1000,full_hold_and_interruption_reset_passed=True))
    for cause in ('mode','emergency'):
        f=fixture();enter(f);step(f,110000)
        f.p(1,0) if cause=='mode' else f.p(1406,1)
        step(f,110001)
        ck(cause+' clears active clocks',[f.var('PSC316DefrostRunMs',index=i,width=4) for i in range(2)],[0,0])
        ck(cause+' ends defrost',f.var('PSC316DefrostState'),0)
    q=dict(passed=True,scope='Actual compiled ARM execution; no hardware/serial claims',checks=ROWS,
        old_image_reproductions=old,additional_condition_hold_audit=audit)
    (DAY/'ARM_regression.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print('ARM PASS',len(ROWS),'additional condition holds',audit,flush=True)

if __name__=='__main__':main()
