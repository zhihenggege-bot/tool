"""Reproduce both issues with bus context, cache, IO1470 and physicalGPIO.
No firmware edits, no forcedfault/output/timingRAM, no station/config changes.
"""
import json
import struct
import time
import traceback
from contextlib import ExitStack
import deploy_production_v1064_v1246_20261118 as d
from build_factory_io34_20261126 import OUT,DAY,inventory
from diagnose_manual_do_20261126 import BOARDS,read_params

def main():
    folder=DAY/'两处问题再次复测';folder.mkdir();path=folder/'复测结果.json'
    q=dict(started=d.now(),completed=False,issues=[],writes=[],observations=[],scope='normalHMIwrites,SWDread,masterhaltforactualUARTsilence;no firmware changes or station changes')
    c=d.client();stack=ExitStack();attached=[];stream=(folder/'原始同步采样.jsonl').open('x',encoding='utf8',buffering=1)
    master=None;debug=None;halted=False;notice=0;last=None
    def save():path.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    def rd(a,n=1):return c.read_holding_registers(1,a,n)
    def wr(a,v):q['writes'].append(dict(at=d.now(),t=time.monotonic(),address=a,value=v));save();c.write_single_register(1,a,v)
    def snapshot(label):
        nonlocal notice,last
        z=dict(at=d.now(),t=time.monotonic(),label=label,boards=[])
        for t,sy,name in attached:
            u64=lambda key:int.from_bytes(bytes(t.read_memory_block8(sy[key],8)),'little')
            r=dict(board=name,gate=read_params(t,sy,1300,1)[0],tick=u64('Systick_1ms'))
            if name=='330':
                r.update(command=read_params(t,sy,2892,16),IO=[read_params(t,sy,1740,1)[0],read_params(t,sy,1810,1)[0]],
                    cache=[t.read16(sy['UnitReadStatus']+196*u+120) for u in (3,4)],comm=[t.read16(sy['UnitCommErr']+2*u) for u in (3,4)],
                    last_response=list(struct.unpack('<4Q',bytes(t.read_memory_block8(sy['PSC316UnitLastRespTick'],32)))),
                    scheduler={k:t.read8(sy[k]) for k in ('wasEnabled','unit','phase','releaseLeft','ModuleNum')},
                    bus={k:t.read8(sy[k]) for k in ('PSC316BusActive','PSC316BusUnit','PSC316BusFunction')},
                    bus_addr=t.read16(sy['PSC316BusAddress']),bus_count=t.read16(sy['PSC316BusCount']),bus_tick=u64('PSC316BusTick'),
                    uart_buffer=bytes(t.read_memory_block8(sy['ucUart5Buff'],40)).hex(),state=read_params(t,sy,709,1)[0])
                assert r['state']==0,r
            else:
                pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
                r.update(station=read_params(t,sy,197,1)[0],GPIO=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)],
                    output=list(t.read_memory_block8(sy['output'],8)),IO1470=read_params(t,sy,1470,1)[0],command=read_params(t,sy,1302,8),active=t.read8(sy['FactoryIOActive']),blocked=t.read8(sy['FactoryIOBlocked']),frame_at=u64('FactoryIOFrameAt'),start_at=u64('FactoryIOStartedAt'))
            z['boards'].append(r)
        stream.write(json.dumps(z,ensure_ascii=False,separators=(',',':'))+'\n')
        sig=[(r['gate'],r.get('GPIO'),r.get('IO'),r.get('comm'),r.get('blocked')) for r in z['boards']]
        if sig!=last:q['observations'].append(z);save();last=sig
        if z['t']-notice>25:print('TRACE',label,'masterIO',z['boards'][0]['IO'],'comm',z['boards'][0]['comm'],'out',[(b['station'],b['gate'],b['GPIO'],b['blocked']) for b in z['boards'][1:]],flush=True);notice=z['t']
        return z
    def ordered(z):return sorted(z['boards'][1:],key=lambda b:b['station'])
    def mask(z):return [sum(v<<(8+i) for i,v in enumerate(b['GPIO'])) for b in ordered(z)]
    def wait(label,fn,timeout=35):
        deadline=time.monotonic()+timeout
        while True:
            z=snapshot(label)
            if fn(z):print('OBSERVED',label,flush=True);return z
            assert time.monotonic()<deadline,('timeout',label,z);time.sleep(.035)
    def clear():
        wr(1300,0)
        return wait('completeexit',lambda z:z['boards'][0]['gate']==0 and not any(z['boards'][0]['command']) and mask(z)==[0,0] and all(b['gate']==0 and b['blocked']==0 for b in ordered(z)))
    def start():
        clear();wr(1300,1);wr(2896,1);wr(2905,1)
        return wait('bothGPIOON',lambda z:mask(z)==[0x1000,0x2000])
    try:
        q['source_inventory_before']=inventory();q['before']={str(a):rd(a,n) for a,n in ((388,1),(398,1),(709,1),(1300,19),(2892,16),(1319,1),(1343,2),(1926,42),(1974,42))};save()
        assert q['before']['388']==[4] and q['before']['398']==[0] and q['before']['709']==[0] and not any(q['before']['1300']+q['before']['2892'])
        for name,uid,target,_ in BOARDS:
            ss=stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}))
            image=OUT/('PRODUCTION/PSC330_V10.79_PRODUCTION.hex' if name=='330' else 'PRODUCTION/PSC316_V12.58_PRODUCTION.hex');d.verify(ss.target,image);attached.append((ss.target,d.symbols(image.with_suffix('.axf')),name))
        master=attached[0][0];q['baseline']=snapshot('baseline');assert [b['station'] for b in ordered(q['baseline'])]==[3,4]
        start();until=time.monotonic()+100;feedback=[]
        while time.monotonic()<until:
            z=snapshot('issue1 steadyhold feedbackcache');assert mask(z)==[0x1000,0x2000],('actualGPIOdrop',z)
            feedback.append(z);time.sleep(.035)
        q['feedback_hold_samples']=len(feedback);q['feedback_reproduced']=any(any(z['boards'][0]['IO'][i]&0xff00==0 for i in (0,1)) for z in feedback)
        assert q['feedback_reproduced'],'feedbackzeronotreproduced'
        q['issues'].append(dict(name='masterfeedbackzero whileGPIOheld',reproduced=True));save();print('ISSUE1 REPRODUCED',flush=True)
        # Real UARTsilence establishesblockedstate, without changing316 RAM.
        debug=master.read32(0xE0042008);master.write32(0xE0042008,debug|0x1800);master.halt();halted=True
        q['silence_begin']=snapshot('masterhalt realUARTsilence');save()
        q['blocked_both']=wait('both316linkexpired GPIOOFF',lambda z:mask(z)==[0,0] and all(b['blocked']==1 and b['gate']==0 for b in ordered(z)),timeout=17);save()
        master.resume();halted=False;master.write32(0xE0042008,debug)
        until=time.monotonic()+8
        while time.monotonic()<until:
            z=snapshot('restoredUART stalegate1 blocked');assert mask(z)==[0,0] and all(b['blocked']==1 for b in ordered(z));time.sleep(.04)
        wr(1300,0)
        partial=wait('capturefirstrelease pendinglaterunits',lambda z:z['boards'][0]['scheduler']['releaseLeft']==4 and z['boards'][0]['scheduler']['phase']==2 and z['boards'][0]['bus_addr']==1300 and z['boards'][0]['bus']['PSC316BusUnit']==1,timeout=10)
        q['partial_release']=partial;save();wr(1300,1)
        q['reentry_reset']=wait('reentryzeroscounterbefore3and4release',lambda z:z['boards'][0]['scheduler']['releaseLeft']==0 and z['boards'][0]['scheduler']['wasEnabled']==1);save()
        until=time.monotonic()+18;reentry=[]
        while time.monotonic()<until:
            z=snapshot('issue2 quickreentry remainblocked');assert mask(z)==[0,0],('unexpectedrearm',z);reentry.append(z);time.sleep(.04)
        assert all(b['blocked']==1 for b in ordered(reentry[-1])),reentry[-1]
        q['issues'].append(dict(name='quickreentryclearsreleasequeue3and4neverreceivegate0',reproduced=True,partial_release=partial,reentry_reset=q['reentry_reset'],final=reentry[-1]));save();print('ISSUE2 REPRODUCED',flush=True)
        # Control: samehardware/samecommands but waitfull0 removesblock.
        q['negative_control_exit']=clear();wr(1300,1);wr(2896,1);wr(2905,1)
        q['negative_control_rearmed']=wait('fullreleasebeforegate1 bothrearm',lambda z:mask(z)==[0x1000,0x2000]);save()
        clear();q['completed']=True
    except BaseException:q['error']=traceback.format_exc();save();raise
    finally:
        try:
            if halted:master.resume();halted=False
            if debug is not None:master.write32(0xE0042008,debug)
            if attached:q['cleanup_snapshot']=clear()
            q['after']={str(a):rd(a,n) for a,n in ((388,1),(398,1),(709,1),(1300,19),(2892,16),(1319,1),(1343,2),(1926,42),(1974,42))}
            for key in ('388','398','709','1319','1343','1926','1974'):assert q['after'][key]==q['before'][key],('configchanged',key)
            assert q['source_inventory_before']==inventory();q['restored']=True
        except BaseException:q['cleanup_error']=traceback.format_exc();save();raise
        finally:stack.close();c.close();stream.close();q['finished']=d.now();save()
    print('BOTH ISSUES REPRODUCED AND CONFIG RESTORED',flush=True)

if __name__=='__main__':main()
