"""Actual ARM old/new tests: only optional NTC2/3 change alarm membership."""
import json
import traceback
from build_optional_ntc_v1088_20261202 import R, OUT, OLD, DAY
from test_defrost_lifecycle_arm import Firmware
from unicorn import UC_HOOK_MEM_WRITE

IMAGE=OUT/'PRODUCTION/PSC330_V10.88_PRODUCTION.axf'
ROWS=[]


def ck(name,actual,expected):
    row=dict(name=name,actual=actual,expected=expected,passed=actual==expected)
    ROWS.append(row)
    assert row['passed'],row


def fixture(image=IMAGE):
    f=Firmware(image)
    f.uc.mem_map(0x22000000,0x100000)
    def bitband(uc,access,address,size,value,_):
        offset=address-0x22000000; target=0x20000000+offset//32
        mask=1<<((offset%32)//4); old=bytes(uc.mem_read(target,1))[0]
        uc.mem_write(target,bytes([(old|mask) if value else (old&~mask)]))
    f.uc.hook_add(UC_HOOK_MEM_WRITE,bitband,begin=0x22000000,end=0x220fffff)
    for a,v in {1:0,236:0,25:2,214:5,315:0,333:0,335:0,338:0,
                346:0,374:0,377:2,381:0,138:0,139:0}.items(): f.p(a,v)
    f.var('BoardAddressSet',0); f.var('Systick_1ms',20000);f.var('uc100ms',1)
    return f


def bad(f,ch,n=50):
    f.var('SensorStatus',1,ch+5,1)
    for _ in range(n): f.call('SensorErrAction')


def flags(f):return [f.p(600),f.p(599)]


def main():
    q=dict(hardware_access=False,checks=ROWS,passed=False)
    try:
        f=fixture(OLD/'PSC330_V10.87_PRODUCTION.axf')
        bad(f,2);bad(f,3)
        ck('old ARM reproduces both unused alarms with masks0',flags(f),[1,1])
        for mode in (0,1,2,3,4,5):
            for mask in (0,1):
                f=fixture();f.p(236,mode);f.p(138,mask);f.p(139,mask)
                f.var('SensorErr',1,7,1);f.var('SensorErr',1,8,1)
                bad(f,2);bad(f,3)
                ck(f'unused both mode{mode} mask{mask}',flags(f),[0,0])
                ck('unused timers cleared',[f.var('SensorErrCount',index=i,width=4) for i in (7,8)],[0,0])
                ck('raw fault diagnostics preserved',[f.var('SensorStatus',index=i,width=1) for i in (7,8)],[1,1])
        consumers=[('ambient compressor',{315:1},[1,0]),
            ('water antifreeze',{346:100},[1,0]),
            ('AO preheat ambient',{333:1,374:0},[1,0]),
            ('staged preheat ambient',{333:2,374:0},[1,0]),
            ('three-stage preheat ambient',{333:3,374:0},[1,0]),
            ('SCR preheat ambient',{333:4,374:0},[1,0]),
            ('AO preheat post PID',{333:1,374:1},[0,1]),
            ('enthalpy fresh valve',{335:2,377:1},[1,0]),
            ('enthalpy exhaust valve',{338:2,377:1},[1,0]),
            ('enthalpy mix valve',{381:1,377:1},[1,0]),
            ('both antifreeze and post PID',{346:100,333:1,374:1},[1,1])]
        for name,settings,want in consumers:
            for mask in (0,1):
                f=fixture()
                for a,v in settings.items():f.p(a,v)
                f.p(138,mask);f.p(139,mask)
                bad(f,2);bad(f,3)
                ck(name+f' mask{mask} fault membership',flags(f),want)
                f.call('BoardErrAction')
                ck(name+' partial stop preserved',f.var('IndoorSensorPartialStopFlag'),1)
        for ch,alarm,config in ((2,600,{346:100}),(3,599,{333:1,374:1})):
            f=fixture()
            for a,v in config.items():f.p(a,v)
            bad(f,ch,49);ck(f'NTC{ch} 4.9s no early fault',f.p(alarm),0)
            bad(f,ch,1);ck(f'NTC{ch} full5s confirms fault',f.p(alarm),1)
            f.var('SensorStatus',0,ch+5,1);f.call('SensorErrAction')
            ck(f'NTC{ch} restored input keeps required latch',f.p(alarm),1)
            f.p(524,1);f.call('ErrorReset');f.call('SensorErrAction')
            ck(f'NTC{ch} normal reset clears healthy fault',f.p(alarm),0)
        f=fixture();f.p(346,100);bad(f,2)
        f.p(346,0);f.call('SensorErrAction');ck('disable last consumer clears stale latch',f.p(600),0)
        f.p(346,100);bad(f,2,49);ck('reenable starts new confirmation at0',f.p(600),0)
        bad(f,2,1);ck('reenable fault after full confirmation',f.p(600),1)
        for ch in (0,1,4,5,6):
            ans=[]
            for image in (OLD/'PSC330_V10.87_PRODUCTION.axf',IMAGE):
                f=fixture(image);bad(f,ch)
                ans.append([f.var('SensorErr',index=ch+5,width=1),f.var('SensorErrCount',index=ch+5,width=4)])
            ck(f'other NTC{ch} fault/timer unchanged',ans[1],ans[0])
        q.update(passed=True,count=len(ROWS))
    except BaseException:q['error']=traceback.format_exc();raise
    finally:(DAY/'ARM验证.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print('OPTIONAL NTC ARM PASS',len(ROWS),flush=True)


if __name__=='__main__':main()
