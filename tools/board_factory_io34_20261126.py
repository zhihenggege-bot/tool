"""Real330->316 station3/4 cabinet sweep. SWD changes station setup ONLY."""
import json
import time
import traceback
import argparse
from contextlib import ExitStack
import deploy_production_v1064_v1246_20261118 as d
from build_factory_io34_20261126 import R,OUT,DAY
from diagnose_manual_do_20261126 import BOARDS,read_params

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--attempt',default='');args=parser.parse_args()
    suffix=('_'+args.attempt) if args.attempt else ''
    path=DAY/('board_DO_sweep'+suffix+'.json');assert not path.exists()
    q=dict(started=d.now(),passed=False,scope='two existing316 temporarily station3/4; actual normal HMI commands through330; read-only GPIO/output observation; no fault/output/timer forcing',checks=[],writes=[],events=[])
    def save():path.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    stack=ExitStack();c=d.client();attached=[];stream=(DAY/('board_DO_samples'+suffix+'.jsonl')).open('x',encoding='utf8',buffering=1);last=None
    def wr(a,v):
        q['writes'].append(dict(at=d.now(),address=a,value=v));save();c.write_single_register(1,a,v)
    def sample(label):
        nonlocal last
        z=dict(at=d.now(),t=time.monotonic(),label=label,boards=[])
        for t,sy,name in attached:
            r=dict(board=name,gate=read_params(t,sy,1300,1)[0])
            if name=='330':
                r.update(extended=read_params(t,sy,2892,16),state=read_params(t,sy,709,1)[0],count=read_params(t,sy,388,1)[0],
                    feedback=[read_params(t,sy,1600+70*u,1)[0] for u in range(4)],online=[read_params(t,sy,1872+48*u,1)[0] for u in range(4)])
                assert r['state']==0
            else:
                pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
                r.update(station=read_params(t,sy,197,1)[0],commands=read_params(t,sy,1302,8),GPIO=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)],
                    active=t.read8(sy['FactoryIOActive']),blocked=t.read8(sy['FactoryIOBlocked']),frame_at=int.from_bytes(bytes(t.read_memory_block8(sy['FactoryIOFrameAt'],8)),'little'),tick=int.from_bytes(bytes(t.read_memory_block8(sy['Systick_1ms'],8)),'little'))
            z['boards'].append(r)
        stream.write(json.dumps(z,ensure_ascii=False,separators=(',',':'))+'\n')
        sig=[(r.get('GPIO'),r.get('gate'),r.get('blocked')) for r in z['boards']]
        if sig!=last:q['events'].append(z);save();last=sig
        return z
    def wait(label,predicate,timeout=35,stable=.3):
        deadline=time.monotonic()+timeout;first=None
        while True:
            z=sample(label)
            if predicate(z):
                if first is None:first=z['t']
                if z['t']-first>=stable:
                    q['checks'].append(dict(name=label,passed=True,observed=z));save();print('PASS',label,flush=True);return z
            else:first=None
            assert time.monotonic()<deadline,('timeout',label,z);time.sleep(.12)
    def alloff(z):return all(not any(r['GPIO']) for r in z['boards'][1:])
    original={}
    try:
        q['before']=d.snap(c);q['count_before']=c.read_holding_registers(1,388,1)[0];save()
        assert q['before']['700'][9]==0 and q['before']['398']==[0] and q['before']['1300']==[0]
        for label,uid,target,_ in BOARDS:
            ss=stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}))
            image=OUT/('PRODUCTION/PSC330_V10.79_PRODUCTION.hex' if label=='330' else 'PRODUCTION/PSC316_V12.58_PRODUCTION.hex')
            d.verify(ss.target,image);attached.append((ss.target,d.symbols(image.with_suffix('.axf')),label))
            if label!='330':original[label]=read_params(ss.target,attached[-1][1],197,1)[0]
        q['station_before']=original;save();assert sorted(original.values())==[1,2]
        wait('baseline all outputs off',alloff)
        wr(388,4)
        # Gateway deliberately forbids station-changing writes. Test setup uses
        # local SWD station configuration only; commands still use normalMCGS path.
        for i,(t,sy,name) in enumerate(attached[1:]):
            t.write16(sy['Parameter']+197*2,i+3)
        wait('temporary3/4 online at330',lambda z:z['boards'][0]['online'][2:]==[1,1] and [r['station'] for r in z['boards'][1:]]==[3,4],timeout=60)
        wr(1300,1)
        wait('both316 granted factory sessions',lambda z:all(r['active']==1 and r['gate']==1 for r in z['boards'][1:]))
        # Observe >10seconds independently of command changes to expose leases.
        until=time.monotonic()+13
        while time.monotonic()<until:
            z=sample('fourunit refresh lease observation')
            assert all(r['gate']==1 and not r['blocked'] for r in z['boards'][1:]),('lease expired under4unit scan',z)
            time.sleep(.16)
        for unit,base in ((3,2892),(4,2900)):
            for bit in range(8):
                if bit in (0,4):
                    wr(1300,0)
                    wait(f'unit{unit} group{bit} explicit session reset',lambda z:alloff(z) and all(r['gate']==0 and r['blocked']==0 for r in z['boards'][1:]))
                    wr(1300,1)
                    wait(f'unit{unit} group{bit} fresh session',lambda z:all(r['active']==1 and r['gate']==1 for r in z['boards'][1:]))
                wr(base+bit,1);want=[[0]*8,[0]*8];want[unit-3][bit]=1
                wait(f'unit{unit} Y{bit:02} ON isolated',lambda z,w=want:[r['GPIO'] for r in z['boards'][1:]]==w)
                # Verify real software output mirror, not just command echo.
                wait(f'unit{unit} Y{bit:02} mirrored at330',lambda z,u=unit,b=bit:z['boards'][0]['online'][u-1]==1 and bool(z['boards'][0]['feedback'][u-1]&(1<<(8+b))),timeout=25,stable=0)
                wr(base+bit,0);wait(f'unit{unit} Y{bit:02} OFF',alloff)
        wr(2896,1);wr(2905,1)
        wait('both units independent valves ON',lambda z:z['boards'][1]['GPIO']==[0,0,0,0,1,0,0,0] and z['boards'][2]['GPIO']==[0,0,0,0,0,1,0,0])
        wr(1300,0)
        wait('explicit gate0 clears all outputs and all extended commands',lambda z:alloff(z) and not any(z['boards'][0]['extended']) and all(r['gate']==0 for r in z['boards'][1:]))
        q['sequence_completed']=True
    except BaseException:q['error']=traceback.format_exc();save();raise
    finally:
        try:
            wr(1300,0)
            if attached:
                wait('cleanup outputs and outdoor gates off before station restore',lambda z:alloff(z) and all(r['gate']==0 and r['blocked']==0 for r in z['boards'][1:]),timeout=25)
                for t,sy,name in attached[1:]:
                    if name in original:t.write16(sy['Parameter']+197*2,original[name])
                wr(388,q.get('count_before',2))
                wait('original1/2 online restored',lambda z:z['boards'][0]['count']==q.get('count_before',2) and z['boards'][0]['online'][:2]==[1,1] and [r['station'] for r in z['boards'][1:]]==[1,2] and alloff(z) and all(r['gate']==0 for r in z['boards'][1:]),timeout=65)
                q['after']=sample('final normal stopped');q['restored']=True
        except BaseException:q['cleanup_error']=traceback.format_exc();save();raise
        finally:stack.close();stream.close();c.close();q['finished']=d.now();save()
    q['passed']=bool(q.get('sequence_completed') and q.get('restored'));save()
    print('BOARD FOUR UNIT PASS',len(q['checks']),flush=True)

if __name__=='__main__':main()
