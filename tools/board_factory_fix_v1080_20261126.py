"""Board regression: actual3/4 GPIO, fast reentry, real300s, real UART silence.
No station/config changes, no forced output/fault/timer values.
"""
import json
import struct
import time
import traceback
import argparse
from contextlib import ExitStack
import deploy_production_v1064_v1246_20261118 as d
from build_factory_fix_v1080_20261126 import OUT,DAY,inventory
from diagnose_manual_do_20261126 import BOARDS,read_params

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--attempt',default='1');args=ap.parse_args()
    folder=DAY/('板测_'+args.attempt);folder.mkdir();path=folder/'结果.json'
    q=dict(started=d.now(),passed=False,checks=[],writes=[],events=[],scope='actual DIP3/4, normal HMI writes, SWD read GPIO; master halt only creates UART silence; no316 RAM writes')
    c=d.client();stack=ExitStack();attached=[];stream=(folder/'同步原始采样.jsonl').open('x',encoding='utf8',buffering=1)
    master=None;debug=None;halted=False;last=None;notice=0
    def save():path.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    def wr(a,v):
        q['writes'].append(dict(at=d.now(),t=time.monotonic(),address=a,value=v));save();c.write_single_register(1,a,v)
    def sample(label):
        nonlocal last,notice
        z=dict(at=d.now(),t=time.monotonic(),label=label,boards=[])
        for t,sy,name in attached:
            u64=lambda k:int.from_bytes(bytes(t.read_memory_block8(sy[k],8)),'little')
            r=dict(board=name,gate=read_params(t,sy,1300,1)[0],tick=u64('Systick_1ms'))
            if name=='330':
                r.update(commands=read_params(t,sy,2892,16),state=read_params(t,sy,709,1)[0],count=read_params(t,sy,388,1)[0],valid=read_params(t,sy,2908,4),
                    IO=[read_params(t,sy,a,1)[0]&65535 for a in (1740,1810)],comm=[t.read16(sy['UnitCommErr']+u*2) for u in (3,4)],
                    last_response=list(struct.unpack('<4Q',bytes(t.read_memory_block8(sy['PSC316UnitLastRespTick'],32)))),
                    release=list(t.read_memory_block8(sy['FIOReleaseNeeded'],4)),release_ack=list(t.read_memory_block8(sy['FIOReleaseAck'],4)),owned=t.read8(sy['FIOOwned']),generation=t.read32(sy['FIOGeneration']),
                    bus={k:t.read8(sy[k]) for k in ('PSC316BusActive','PSC316BusUnit','PSC316BusFunction','FIOTxKind')},bus_addr=t.read16(sy['PSC316BusAddress']))
                assert r['state']==0 and r['count']==4,r
            else:
                pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
                r.update(station=read_params(t,sy,197,1)[0],GPIO=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)],
                    IO1470=read_params(t,sy,1470,1)[0]&65535,commands=read_params(t,sy,1302,8),active=t.read8(sy['FactoryIOActive']),blocked=t.read8(sy['FactoryIOBlocked']),frame_at=u64('FactoryIOFrameAt'),start_at=u64('FactoryIOStartedAt'))
            z['boards'].append(r)
        stream.write(json.dumps(z,ensure_ascii=False,separators=(',',':'))+'\n')
        sig=[(r['gate'],r.get('GPIO'),r.get('IO'),r.get('comm'),r.get('valid'),r.get('blocked'),r.get('release'),r.get('owned')) for r in z['boards']]
        if sig!=last:q['events'].append(z);save();last=sig
        if z['t']-notice>25:
            print('TRACE',label,'IO',z['boards'][0]['IO'],'valid',z['boards'][0]['valid'][2:],'GPIO',[(r['station'],r['GPIO'],r['blocked']) for r in z['boards'][1:]],flush=True);notice=z['t']
        return z
    def ordered(z):return sorted(z['boards'][1:],key=lambda r:r['station'])
    def masks(z):return [sum(v<<(8+i) for i,v in enumerate(r['GPIO'])) for r in ordered(z)]
    def wait(label,fn,timeout=22,stable=.25):
        end=time.monotonic()+timeout;since=None
        while True:
            z=sample(label)
            if fn(z):
                if since is None:since=z['t']
                if z['t']-since>=stable:
                    q['checks'].append(dict(name=label,passed=True,observed=z));save();print('PASS',label,flush=True);return z
            else:since=None
            assert time.monotonic()<end,('timeout',label,z);time.sleep(.035)
    def clear():
        wr(1300,0)
        return wait('explicit0 exit live3/4 then return normal scheduler',lambda z:z['boards'][0]['gate']==0 and not any(z['boards'][0]['commands']) and masks(z)==[0,0] and all(r['gate']==0 and r['blocked']==0 for r in ordered(z)) and z['boards'][0]['owned']==0)
    def command_on():wr(2896,1);wr(2905,1)
    def expected(z,want):
        a=z['boards'][0]
        return masks(z)==want and a['valid'][2:]==[1,1] and a['comm']==[0,0] and [v&0xff00 for v in a['IO']]==want
    def start():
        clear();wr(1300,1);command_on()
        return wait('GPIO AND valid master feedback both ON',lambda z:expected(z,[0x1000,0x2000]))
    def hold(label,seconds):
        rows=[];end=time.monotonic()+seconds
        while time.monotonic()<end:
            z=sample(label);assert expected(z,[0x1000,0x2000]),('GPIO/comm/valid feedback discrepancy',z);rows.append(z);time.sleep(.035)
        return rows
    try:
        q['source_before']=inventory();q['before']={str(a):c.read_holding_registers(1,a,n) for a,n in ((388,1),(398,1),(709,1),(1300,19),(2892,16),(1319,1),(1343,2),(1926,42),(1974,42))};save()
        assert q['before']['388']==[4] and q['before']['398']==[0] and q['before']['709']==[0] and not any(q['before']['1300']+q['before']['2892'])
        for name,uid,target,_ in BOARDS:
            ss=stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}))
            image=OUT/('PRODUCTION/PSC330_V10.80_PRODUCTION.hex' if name=='330' else 'PRODUCTION/PSC316_V12.58_PRODUCTION.hex')
            d.verify(ss.target,image);attached.append((ss.target,d.symbols(image.with_suffix('.axf')),name))
        master=attached[0][0];q['baseline']=sample('baseline');assert [r['station'] for r in ordered(q['baseline'])]==[3,4]
        q['outdoor_config_before']={name:dict(settings=read_params(t,sy,165,33),eev=read_params(t,sy,18,11),ambient=read_params(t,sy,1298,1)) for t,sy,name in attached[1:]};save()
        start();hold('initial steady hold',15)
        # Several rapidzero/one edges, without waiting for any outdoor reply.
        q['rapid_reentry']=[]
        for trial in range(5):
            wr(1300,0);wr(1300,1);command_on()
            ready=wait(f'rapid0/1 trial{trial+1} zeroqueue completes GPIO restored',lambda z:expected(z,[0x1000,0x2000]) and z['boards'][0]['release'][2:]==[0,0] and all(r['gate']==1 and r['blocked']==0 for r in ordered(z)))
            hold(f'rapidtrial{trial+1} stable',3);q['rapid_reentry'].append(ready);save()
        clear();wr(1300,1)
        wait('new session ready for16DO sweep',lambda z:all(r['gate']==1 and r['active']==1 for r in ordered(z)))
        for unit,base in ((3,2892),(4,2900)):
            for bit in range(8):
                wr(base+bit,1);want=[0,0];want[unit-3]=1<<(8+bit)
                wait(f'unit{unit} Y{bit:02} ON exact GPIO and validfeedback',lambda z,w=want:expected(z,w))
                wr(base+bit,0);wait(f'unit{unit} Y{bit:02} OFF exact GPIO and validfeedback',lambda z:expected(z,[0,0]))
        clear();begin=time.monotonic();wr(1300,1);command_on()
        wait('300s hold begins matchedGPIO and feedback',lambda z:expected(z,[0x1000,0x2000]))
        times={u:[] for u in (3,4)};validage={u:[] for u in (3,4)};samples=0
        while True:
            z=sample('real300s constantDO feedback integrity');a=z['boards'][0]
            if a['gate']==0:
                q['master300_elapsed_s']=z['t']-begin;q['master300_exit']=z;save();assert 297<=q['master300_elapsed_s']<=305;break
            assert expected(z,[0x1000,0x2000]),('300s actualGPIO or validfeedback drop',z)
            samples+=1
            for u in (3,4):
                tick=a['last_response'][u-1]
                if not times[u] or times[u][-1]!=tick:times[u].append(tick)
                validage[u].append(a['tick']-tick)
            assert time.monotonic()-begin<310,'300s did not exit';time.sleep(.035)
        q['continuous_hold']=dict(samples=samples,feedback_zero_count=0,comm_error_count=0,invalid_count=0,max_observed_response_age_ms={u:max(v) for u,v in validage.items()},max_observed_response_gap_ms={u:max(y-x for x,y in zip(v,v[1:])) for u,v in times.items()});save()
        q['alloff_after300']=wait('300s exit allGPIOoff and owner released',lambda z:masks(z)==[0,0] and all(r['gate']==0 for r in ordered(z)) and z['boards'][0]['owned']==0)
        print('REAL300s PASS',q['continuous_hold'],flush=True)
        start();debug=master.read32(0xE0042008);master.write32(0xE0042008,debug|0x1800);master.halt();halted=True
        q['halt_begin']=sample('masterhalt realUARTsilence');edges={};end=time.monotonic()+17
        while True:
            z=sample('10s linklease watch masterhalt')
            for r in ordered(z):
                if not any(r['GPIO']) and r['station'] not in edges:edges[r['station']]=dict(elapsed_after_lastframe_s=(r['tick']-r['frame_at'])/1000,snapshot=r)
            if len(edges)==2:break
            assert time.monotonic()<end,('lease not expired',z);time.sleep(.035)
        q['linklease']=edges;save();assert all(9.9<=e['elapsed_after_lastframe_s']<=10.4 for e in edges.values()),edges
        master.resume();halted=False;master.write32(0xE0042008,debug)
        end=time.monotonic()+12
        while time.monotonic()<end:
            z=sample('resume stalegate1 cannot rearm blocked316');assert masks(z)==[0,0] and all(r['blocked']==1 for r in ordered(z));time.sleep(.035)
        q['checks'].append(dict(name='12s restoredUART stalegate1 cannot bypass blocked',passed=True));save()
        wr(1300,0);wr(1300,1);command_on()
        q['blocked_quick_reentry']=wait('blocked3/4 rapid0/1 must finishzero then actually rearm',lambda z:expected(z,[0x1000,0x2000]) and all(r['blocked']==0 and r['gate']==1 for r in ordered(z)))
        hold('rearmed stable',10);clear();q['sequence_completed']=True
    except BaseException:q['error']=traceback.format_exc();save();raise
    finally:
        try:
            if halted:master.resume();halted=False
            if debug is not None:master.write32(0xE0042008,debug)
            if attached:q['cleanup']=clear()
            q['after']={str(a):c.read_holding_registers(1,a,n) for a,n in ((388,1),(398,1),(709,1),(1300,19),(2892,16),(1319,1),(1343,2),(1926,42),(1974,42))}
            # Direct board parameters prove no settings changed even if normal3/4
            # HMI mirrors temporarily await a new poll after factory exit.
            q['outdoor_final_settings']=[]
            for t,sy,name in attached[1:]:
                after=dict(settings=read_params(t,sy,165,33),eev=read_params(t,sy,18,11),ambient=read_params(t,sy,1298,1))
                q['outdoor_final_settings'].append(dict(board=name,values=after))
                assert after==q['outdoor_config_before'][name],('outdoor settings changed',name,after)
            for key in ('388','398','709','1319','1343'):assert q['after'][key]==q['before'][key],('configchanged',key)
            assert not any(q['after']['1300']+q['after']['2892']) and inventory()==q['source_before'];q['restored']=True
        except BaseException:q['cleanup_error']=traceback.format_exc();save();raise
        finally:stack.close();c.close();stream.close();q.update(finished=d.now(),passed=bool(q.get('sequence_completed') and q.get('restored')));save()
    print('V10.80 BOARD PASS',len(q['checks']),'stations3/4 preserved',flush=True)

if __name__=='__main__':main()
