"""RealGPIO hold, masterCPU-halt communication interruption, explicit rearm.
Power loads isolated per user's existing confirmation. No forcedfaults/DO/timers.
"""
import json
import time
import traceback
import argparse
from contextlib import ExitStack
import deploy_production_v1064_v1246_20261118 as d
from build_factory_io34_20261126 import OUT,DAY
from diagnose_manual_do_20261126 import BOARDS,read_params

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--hold-seconds',type=int,default=90);parser.add_argument('--full300',action='store_true');args=parser.parse_args()
    folder=DAY/'当前3和4号补测';path=folder/'GPIO保持及真实断链.json';assert not path.exists()
    q=dict(started=d.now(),passed=False,checks=[],writes=[],events=[],scope='actual3/4; normal330Modbus;GPIOreadback;masterdebuggerhalt causesactualUARTsilence,notphysicalunplug;watchdogfreezeonlymasterduringhalt')
    c=d.client();stack=ExitStack();attached=[];last=None;notice=0;master=None;debug=None;halted=False
    stream=(folder/'GPIO保持及断链采样.jsonl').open('x',encoding='utf8',buffering=1)
    def save():path.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    def wr(a,v):q['writes'].append(dict(at=d.now(),t=time.monotonic(),address=a,value=v));save();c.write_single_register(1,a,v)
    def sample(label):
        nonlocal last,notice
        z=dict(at=d.now(),t=time.monotonic(),label=label,boards=[])
        for t,sy,name in attached:
            r=dict(board=name,gate=read_params(t,sy,1300,1)[0],tick=int.from_bytes(bytes(t.read_memory_block8(sy['Systick_1ms'],8)),'little'))
            if name=='330':r.update(commands=read_params(t,sy,2892,16),IO=[read_params(t,sy,1740,1)[0],read_params(t,sy,1810,1)[0]],unit_comm=[t.read16(sy['UnitCommErr']+i*2) for i in range(5)],state=read_params(t,sy,709,1)[0])
            else:
                pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
                r.update(station=read_params(t,sy,197,1)[0],GPIO=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)],commands=read_params(t,sy,1302,8),IO1470=read_params(t,sy,1470,1)[0],
                    active=t.read8(sy['FactoryIOActive']),blocked=t.read8(sy['FactoryIOBlocked']),frame_at=int.from_bytes(bytes(t.read_memory_block8(sy['FactoryIOFrameAt'],8)),'little'),start_at=int.from_bytes(bytes(t.read_memory_block8(sy['FactoryIOStartedAt'],8)),'little'),faults=read_params(t,sy,600,28),requests=read_params(t,sy,1400,12),type_fan=read_params(t,sy,165,2),output=list(t.read_memory_block8(sy['output'],8)))
            z['boards'].append(r)
        stream.write(json.dumps(z,ensure_ascii=False,separators=(',',':'))+'\n')
        sig=[(r['gate'],r.get('GPIO'),r.get('IO'),r.get('unit_comm'),r.get('blocked')) for r in z['boards']]
        if sig!=last:q['events'].append(z);save();last=sig
        if z['t']-notice>22:print('TRACE',label,[(r.get('station'),r['gate'],r.get('GPIO'),r.get('IO')) for r in z['boards']],flush=True);notice=z['t']
        return z
    def ordered(z):return sorted(z['boards'][1:],key=lambda r:r['station'])
    def masks(z):return [sum(v<<(8+i) for i,v in enumerate(r['GPIO'])) for r in ordered(z)]
    def wait(label,fn,timeout=35,stable=.4):
        deadline=time.monotonic()+timeout;since=None
        while True:
            z=sample(label)
            if fn(z):
                if since is None:since=z['t']
                if z['t']-since>=stable:q['checks'].append(dict(name=label,passed=True,observed=z));save();print('PASS',label,flush=True);return z
            else:since=None
            assert time.monotonic()<deadline,('timeout',label,z);time.sleep(.07)
    def clear():
        wr(1300,0)
        return wait('explicitgate0 fullyreleases both316 sessions',lambda z:z['boards'][0]['gate']==0 and masks(z)==[0,0] and not any(z['boards'][0]['commands']) and all(r['gate']==0 and r['blocked']==0 for r in ordered(z)))
    try:
        q['before']={str(a):c.read_holding_registers(1,a,n) for a,n in ((388,1),(398,1),(709,1),(1300,19),(2892,16),(1319,1),(1343,2),(1926,42),(1974,42))};save()
        assert q['before']['388']==[4] and q['before']['398']==[0] and q['before']['709']==[0] and not any(q['before']['1300']+q['before']['2892'])
        for label,uid,target,_ in BOARDS:
            ss=stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}))
            image=OUT/('PRODUCTION/PSC330_V10.79_PRODUCTION.hex' if label=='330' else 'PRODUCTION/PSC316_V12.58_PRODUCTION.hex');d.verify(ss.target,image);attached.append((ss.target,d.symbols(image.with_suffix('.axf')),label))
        master=attached[0][0];q['baseline']=sample('baseline');assert [r['station'] for r in ordered(q['baseline'])]==[3,4]
        clear();began_request=time.monotonic();wr(1300,1);wr(2896,1);wr(2905,1)
        on=wait('bothstationGPIOvalvesON',lambda z:masks(z)==[0x1000,0x2000])
        until=(began_request+335) if args.full300 else (time.monotonic()+args.hold_seconds);drops=[];autoexit=None
        while time.monotonic()<until:
            z=sample('continuous GPIO hold plusfeedbackcomparison')
            if args.full300 and z['boards'][0]['gate']==0:
                if autoexit is None:
                    autoexit=z;q['autoexit_master']=z;q['master300_elapsed_s']=z['t']-began_request;save();assert 297<=q['master300_elapsed_s']<=306
                if masks(z)==[0,0] and all(r['gate']==0 for r in ordered(z)):
                    q['autoexit_allGPIOoff']=z;q['allGPIOoff_elapsed_s']=z['t']-began_request;save();break
                time.sleep(.07);continue
            assert masks(z)==[0x1000,0x2000],('actualGPIOdrop',z)
            assert all(r['gate']==1 and r['active']==1 for r in ordered(z)),('sessiondrop',z)
            if [v&0xff00 for v in z['boards'][0]['IO']]!=[0x1000,0x2000]:drops.append(z)
            time.sleep(.07)
        if args.full300:assert autoexit is not None and q.get('autoexit_allGPIOoff'),q
        q['checks'].append(dict(name='actualGPIOreal300sautoexit' if args.full300 else f'actualGPIOholds{args.hold_seconds}s',passed=True,feedbackzero_samples=len(drops),zero_samples=drops));save()
        print('HOLD GPIO PASS; feedbackzero samples',len(drops),flush=True)
        if args.full300:
            clear();wr(1300,1);wr(2896,1);wr(2905,1)
            wait('newsessionGPIOON beforelinktest',lambda z:masks(z)==[0x1000,0x2000])
        # StoponlythemasterCPU to create real bus silence;316 CPUs continue.
        debug=master.read32(0xE0042008);master.write32(0xE0042008,debug|0x1800);master.halt();halted=True
        began=sample('330halt begins actualcommunicationinterruption');q['halt_started']=began;save();edges={}
        deadline=time.monotonic()+17
        while True:
            z=sample('masterhalt31610s lease watch')
            for r in ordered(z):
                if not any(r['GPIO']) and r['station'] not in edges:
                    edges[r['station']]=dict(at=z['at'],elapsed_after_lastframe_s=(r['tick']-r['frame_at'])/1000,snapshot=r);save()
            if len(edges)==2:break
            assert time.monotonic()<deadline,('10s lease didnotclearGPIO',z);time.sleep(.05)
        q['lease_exit']=edges
        assert all(9.9<=r['elapsed_after_lastframe_s']<=10.3 for r in edges.values()),edges
        q['checks'].append(dict(name='10sactualUARTsilence clearsGPIO both316',passed=True,edges=edges));save()
        master.resume();halted=False;master.write32(0xE0042008,debug)
        until=time.monotonic()+20
        while time.monotonic()<until:
            z=sample('communicationrestored stalegate1 mustnotrestart')
            assert z['boards'][0]['gate']==1 and masks(z)==[0,0] and all(r['blocked']==1 for r in ordered(z)),('stalegate rearmed',z)
            time.sleep(.1)
        q['checks'].append(dict(name='20s restoredcommunication stalegate1 noautomaticrestart',passed=True));save()
        # Reproduce the source-confirmed quickreentry problem while316s are
        # safelyblocked/off: issuegate1 afteronlythefirstrelease target.
        wr(1300,0);first_release=None;deadline=time.monotonic()+8
        mt,ms,_=attached[0]
        while time.monotonic()<deadline:
            raw=bytes(mt.read_memory_block8(ms['ucUart5Buff'],29))
            if raw[0]==1 and raw[1]==16 and raw[2:6]==bytes([5,20,0,10]) and raw[7:9]==bytes([0,0]):first_release=dict(at=d.now(),raw=raw.hex());break
            time.sleep(.02)
        if first_release:
            wr(1300,1);until=time.monotonic()+13;observations=[]
            while time.monotonic()<until:
                z=sample('quickgate0then1 pendingreleasecancellation');observations.append(z);assert masks(z)==[0,0],('unexpectedrestart',z);time.sleep(.1)
            if all(r['blocked']==1 for r in ordered(observations[-1])):
                q.setdefault('confirmed_issues',[]).append(dict(name='quickreentry cancelsremaininggate0 releases;laterstations stayblocked',first_release=first_release,final=observations[-1],reproduced=True))
                q['all_acceptance_passed']=False;save();print('CONFIRMED ISSUE quickgate reentry leaves3/4blocked',flush=True)
        else:q['quickreentry_case']='notestablished: firstreleaseframe notcaptured;ARM evidence retained'
        clear();wr(1300,1);wr(2896,1);wr(2905,1)
        wait('explicit0then1 reauthorizesbothGPIO',lambda z:masks(z)==[0x1000,0x2000])
        clear();q['sequence_completed']=True
    except BaseException:q['error']=traceback.format_exc();save();raise
    finally:
        try:
            if halted:master.resume();halted=False
            if debug is not None:master.write32(0xE0042008,debug)
            if attached:clear()
            q['after']={str(a):c.read_holding_registers(1,a,n) for a,n in ((388,1),(398,1),(709,1),(1300,19),(2892,16),(1319,1),(1343,2),(1926,42),(1974,42))}
            for key in ('388','398','1319','1343','1926','1974'):assert q['after'][key]==q['before'][key],('configchanged',key)
            assert not any(q['after']['1300']+q['after']['2892']);q['restored']=True
        except BaseException:q['cleanup_error']=traceback.format_exc();save();raise
        finally:stack.close();c.close();stream.close();q.update(finished=d.now(),passed=bool(q.get('sequence_completed') and q.get('restored')));save()
    print('GPIO HOLD AND REAL BUS INTERRUPTION PASS',flush=True)

if __name__=='__main__':main()
