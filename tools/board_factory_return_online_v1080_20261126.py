"""Keep DIP3/4 unchanged; suspend station3 CPU to test absent-then-online.
All outputsoff before the pause, F1 watchdog freeze temporarily restored.
"""
import json
import time
import traceback
from contextlib import ExitStack
import deploy_production_v1064_v1246_20261118 as d
from build_factory_fix_v1080_20261126 import OUT,DAY
from diagnose_manual_do_20261126 import BOARDS,read_params

def main():
    folder=DAY/'缺席后恢复在线';folder.mkdir();path=folder/'结果.json';q=dict(passed=False,started=d.now(),checks=[],writes=[],scope='pause station3 CPU with allGPIOoff, actual absent responses; no DIP/config/output/timer writes')
    stack=ExitStack();c=d.client();attached=[];paused=None;debug=None;last=None
    stream=(folder/'原始同步采样.jsonl').open('x',encoding='utf8',buffering=1)
    def save():path.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    def wr(a,v):q['writes'].append(dict(at=d.now(),address=a,value=v));save();c.write_single_register(1,a,v)
    def sample(label):
        z=dict(at=d.now(),t=time.monotonic(),label=label,boards=[])
        for t,sy,name in attached:
            r=dict(board=name,gate=read_params(t,sy,1300,1)[0])
            if name=='330':r.update(comm=[t.read16(sy['UnitCommErr']+u*2) for u in (3,4)],release=list(t.read_memory_block8(sy['FIOReleaseNeeded'],4)),ack=list(t.read_memory_block8(sy['FIOReleaseAck'],4)),owned=t.read8(sy['FIOOwned']),IO=read_params(t,sy,1740,1)+read_params(t,sy,1810,1),valid=read_params(t,sy,2908,4),count=read_params(t,sy,388,1)[0],state=read_params(t,sy,709,1)[0],bus=[t.read8(sy[k]) for k in ('PSC316BusUnit','PSC316BusFunction','FIOTxKind')],bus_addr=t.read16(sy['PSC316BusAddress']))
            else:
                pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
                r.update(station=read_params(t,sy,197,1)[0],GPIO=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)],blocked=t.read8(sy['FactoryIOBlocked']))
            z['boards'].append(r)
        stream.write(json.dumps(z,ensure_ascii=False,separators=(',',':'))+'\n');return z
    def unit(z,u):return next(r for r in z['boards'][1:] if r['station']==u)
    def wait(label,fn,timeout=30):
        end=time.monotonic()+timeout
        while True:
            z=sample(label)
            if fn(z):q['checks'].append(dict(name=label,passed=True,observed=z));save();print('PASS',label,flush=True);return z
            assert time.monotonic()<end,('timeout',label,z);time.sleep(.04)
    def clear():
        wr(1300,0);return wait('gate0 normal scheduler restored live3/4',lambda z:z['boards'][0]['owned']==0 and all(r['gate']==0 and not any(r['GPIO']) and r['blocked']==0 for r in z['boards'][1:]))
    try:
        for name,uid,target,_ in BOARDS:
            ss=stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}))
            image=OUT/('PRODUCTION/PSC330_V10.80_PRODUCTION.hex' if name=='330' else 'PRODUCTION/PSC316_V12.58_PRODUCTION.hex');d.verify(ss.target,image);attached.append((ss.target,d.symbols(image.with_suffix('.axf')),name))
        z=clear();assert z['boards'][0]['count']==4 and z['boards'][0]['state']==0
        slave=next(row for row in attached[1:] if read_params(row[0],row[1],197,1)[0]==3)
        q['baseline']=z;save()
        for gate_after in (0,1):
            clear();t=slave[0];debug=t.read32(0xE0042004);t.write32(0xE0042004,debug|0x300);t.halt();paused=t
            # Begin a fresh inspection while unit3 is silent. Unit4 alone acts.
            wr(1300,1);wr(2905,1)
            wait(f'station3 absent gate{gate_after}: station4 ON',lambda z:unit(z,4)['GPIO']==[0,0,0,0,0,1,0,0])
            end=time.monotonic()+8
            while time.monotonic()<end:
                z=sample('station3 no UART responses, station4 independently refreshed');assert not any(unit(z,3)['GPIO']) and unit(z,4)['GPIO'][5]==1;time.sleep(.04)
            wait('true absence sets3 offline while4 stayshealthy',lambda z:z['boards'][0]['comm']==[1,0])
            if gate_after==0:
                wr(1300,0)
                wait('missing3 exit remains pending but normal scheduling resumes',lambda z:z['boards'][0]['owned']==0 and z['boards'][0]['release'][2]==1 and unit(z,4)['gate']==0 and not any(unit(z,4)['GPIO']))
            else:wr(2896,1)
            before=sample(f'before unit3 returns with mastergate{gate_after}');q.setdefault('return_trials',[]).append(dict(mastergate=gate_after,before=before));save()
            t.resume();paused=None;t.write32(0xE0042004,debug);debug=None
            if gate_after==0:
                after=wait('returned3 receives retainedzero, staysnormal allGPIOoff',lambda z:z['boards'][0]['release'][2]==0 and z['boards'][0]['owned']==0 and unit(z,3)['gate']==0 and not any(unit(z,3)['GPIO']),timeout=50)
                end=time.monotonic()+8
                while time.monotonic()<end:
                    z=sample('returned3 normal mode does not enter inspection');assert unit(z,3)['gate']==0 and not any(unit(z,3)['GPIO']);time.sleep(.04)
            else:
                after=wait('returned3 confirmszero before newgate1 command acts',lambda z:z['boards'][0]['release'][2]==0 and unit(z,3)['gate']==1 and unit(z,3)['GPIO']==[0,0,0,0,1,0,0,0] and unit(z,4)['GPIO']==[0,0,0,0,0,1,0,0])
            q['return_trials'][-1]['after']=after;save();clear()
        q['sequence_completed']=True
    except BaseException:q['error']=traceback.format_exc();save();raise
    finally:
        try:
            if paused is not None:paused.resume();paused.write32(0xE0042004,debug);paused=None
            q['final']=clear();q['restored']=True
        except BaseException:q['cleanup_error']=traceback.format_exc();save();raise
        finally:stack.close();c.close();stream.close();q.update(finished=d.now(),passed=bool(q.get('sequence_completed') and q.get('restored')));save()
    print('RETURN ONLINE BOTH GATE MODES PASS',flush=True)

if __name__=='__main__':main()
