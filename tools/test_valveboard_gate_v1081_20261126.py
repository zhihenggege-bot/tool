"""Actual ARM RTU, extension enable/disable, fault and local valve regression."""
import json
import traceback
from test_factory_fix_v1080_20261126 import Bus
from build_valveboard_gate_v1081_20261126 import OUT,OLD,DAY

checks=[]
def ck(name,a,b=True):
    checks.append(dict(name=name,actual=a,expected=b,passed=a==b));assert a==b,checks[-1]
def fixture(count=4,reheat=0,old=False,live=(3,4)):
    b=Bus(live=live,firmware_path=(OLD/'PSC330_V10.80_PRODUCTION.axf') if old else (OUT/'PRODUCTION/PSC330_V10.81_PRODUCTION.axf'))
    b.f.p(388,count);b.f.p(214,count+1);b.f.p(304,reheat);return b

def main():
    q=dict(passed=False,hardware=False,checks=checks)
    try:
        for n in range(1,5):
            b=fixture(n);b.f.p(610,1);b.run(50000)
            ck(f'{n}outdoors, no reheat: no21 traffic',any(r[0]==21 for t,r in b.sent),False)
            ck(f'{n}outdoors, no reheat: obsolete610 clears',b.f.p(610),0)
            ck(f'{n}outdoors, no reheat: timeout counter clears',b.f.var('Valvecount',index=0,width=4),0)
        for n in (1,4):
            a=fixture(n,1,True);b=fixture(n,1)
            for x in (a,b):x.run(60000)
            ck(f'{n}outdoors reheatenabled: existing exactRTU frames unchanged',[(t,r.hex()) for t,r in b.sent],[(t,r.hex()) for t,r in a.sent])
            ck(f'{n}outdoors reheatenabled missing21 triggers610',b.f.p(610),1)
            ck(f'{n}outdoors reheatenabled actual21 writes and reads',set(r[1] for t,r in b.sent if r[0]==21),{3,16})
        b=fixture(4,1,live=(1,2,3,4,21));b.run(45000)
        ck('enabled21 matchingCRC replies prevent610',b.f.p(610),0)
        b.live.remove(21);b.run(60000);ck('true21 loss causes610',b.f.p(610),1)
        b.live.add(21);b.run(15000);ck('matching21 replies clear610',b.f.p(610),0)
        b.live.remove(21);b.run(60000);ck('second actual21 loss protects again',b.f.p(610),1)
        b.f.p(304,0);before=len(b.sent);b.run(15000)
        ck('disableextension clears610',b.f.p(610),0)
        ck('disableextension no further21 traffic',any(r[0]==21 for t,r in b.sent[before:]),False)
        # Exact same local MT5..MT8 stepping on old/new images, independent
        # from station count/optional21. Actual GPIO writes execute in Unicorn.
        for channel in range(5,9):
            a=fixture(4,old=True);b=fixture(4)
            for x in (a,b):
                f=x.f;f.var('uc10ms',1)
                # Resolve real target/current RAM addresses from DWARF macros
                # provided by existing User.h (NewAddValue=1145,Old=1153).
                f.p(1145+channel-1,12);f.p(1153+channel-1,0)
                f.call('EEV_GPIO_Config')
                f.p(860,32)
                for step in range(80):
                    f.p(1144,(channel-1)%4)
                    f.var('Systick_1ms',20000+step*100)
                    f.call(f'MT{channel}Output')
            ck(f'MT{channel} local target/current untouched behavior', [b.f.p(1145+channel-1),b.f.p(1153+channel-1)], [a.f.p(1145+channel-1),a.f.p(1153+channel-1)])
            ck(f'MT{channel} actually stepped',b.f.p(1153+channel-1)>0)
            ck(f'MT{channel} localGPIO unchanged',bytes(b.f.uc.mem_read(0x40020000,0x2000)).hex(),bytes(a.f.uc.mem_read(0x40020000,0x2000)).hex())
        # Existing factory reentry still finishes release and returns normal.
        b=fixture();b.gate(1);b.run(12000);b.gate(0);b.gate(1);b.run(8000)
        ck('quick factory0/1 still confirms release3/4',[b.f.var('FIOReleaseNeeded',index=i,width=1) for i in (2,3)],[0,0])
        b.gate(0);b.run(4000);ck('normal scheduling restored afterfactory',b.f.var('FIOOwned'),0)
        ck('no610 afterfactory withcount4',b.f.p(610),0)
        q['passed']=True
    except BaseException:q['error']=traceback.format_exc();raise
    finally:(DAY/'ARM_regression.json').write_text(json.dumps(q,ensure_ascii=False,indent=2,default=lambda v:sorted(v) if isinstance(v,set) else str(v)),'utf8')
    print('V10.81 ARM PASS',len(checks),flush=True)

if __name__=='__main__':main()
