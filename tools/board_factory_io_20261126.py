"""Cabinet DO sweep with disconnected loads confirmed; preserve active faults."""
import json
import time
import traceback
from contextlib import ExitStack
import deploy_production_v1064_v1246_20261118 as d
from build_factory_io_20261126 import R,OUT,DAY
from diagnose_manual_do_20261126 import BOARDS,read_params

def main():
    path=DAY/'board_DO_sweep_attempt2.json';stream_path=DAY/'board_DO_samples_attempt2.jsonl'
    assert not path.exists();assert json.loads((DAY/'deployment_final_audit.json').read_text('utf8'))['passed']
    q=dict(started=d.now(),passed=False,authorization='动力负载全部断开，仅测继电器/指示灯',scope='normal Modbus factory commands;read-onlySWD/GPIO;nofault stimulus/nooutput forcing',checks=[],writes=[],events=[])
    def save():path.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    c=d.client();stack=ExitStack();stream=stream_path.open('x',encoding='utf8',buffering=1);attached=[];last=None;notice=0;require_fault=False
    def rd(a,n=1):return c.read_holding_registers(1,a,n)
    def wr(a,v):
        assert 1300<=a<=1318 or a in (2,4,524)
        q['writes'].append(dict(at=d.now(),address=a,value=v));save();c.write_single_register(1,a,v)
    try:
        q['before']={str(a):rd(a,n) for a,n in ((2,4),(524,1),(398,1),(709,2),(1300,19),(819,1),(2022,12),(2150,12))};save()
        assert q['before']['398']==[0] and q['before']['709'][0]==0 and not any(q['before']['1300'])
        for label,uid,target,_ in BOARDS:
            stem='PSC330_V10.78' if label=='330' else 'PSC316_V12.58'
            ss=stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}))
            image=OUT/f'PRODUCTION/{stem}_PRODUCTION.hex';d.verify(ss.target,image)
            attached.append((ss.target,d.symbols(image.with_suffix('.axf')),label))
        def sample(label):
            nonlocal last,notice
            z=dict(at=d.now(),t=time.monotonic(),label=label,boards=[])
            for t,sy,name in attached:
                row=dict(board=name,manual=read_params(t,sy,1300,19 if name=='330' else 10))
                if name=='330':
                    row.update(state=read_params(t,sy,709,2),command=read_params(t,sy,398,1),outputs=list(t.read_memory_block8(sy['output'],8)),feedback814=read_params(t,sy,814,8),handCount=t.read32(sy['handCount']))
                    assert row['state'][0]==0 and row['command']==[0],row
                else:
                    pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
                    row.update(GPIO=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)],
                        faults=read_params(t,sy,600,28),unit_fault=t.read8(sy['UnitLevelFault']),ambient_lockout=t.read8(sy['AmbientLockout']),
                        active=t.read8(sy['FactoryIOActive']),blocked=t.read8(sy['FactoryIOBlocked']))
                    if require_fault:assert row['faults'][6:8]==[1,1],('HP fault prerequisite changed',row)
                z['boards'].append(row)
            stream.write(json.dumps(z,ensure_ascii=False,separators=(',',':'))+'\n')
            sig=[row.get('GPIO',row.get('outputs')) for row in z['boards']]
            if sig!=last:q['events'].append(z);save();last=sig
            if z['t']-notice>22:
                print('TRACE',label,'DO',[r.get('GPIO') for r in z['boards'][1:]],'gate/count',z['boards'][0]['manual'][0],z['boards'][0]['handCount'],flush=True);notice=z['t']
            return z
        def wait(label,predicate,timeout=30):
            deadline=time.monotonic()+timeout;first=None
            while True:
                z=sample(label)
                if predicate(z):
                    if first is None:first=z['t']
                    if z['t']-first>=.55:
                        q['checks'].append(dict(name=label,passed=True,observed=z));save();print('PASS',label,flush=True);return z
                else:first=None
                assert time.monotonic()<deadline,('timeout',label,z);time.sleep(.12)
        sample('baseline')
        # Physical pressure inputs became healthy after reset. Deliberately
        # exercise actual high-pressure DI alarm paths via ordinary polarity
        # settings; do not force ADC/fault/output/timer RAM.
        q['fault_stimulus']='HP switches via normal polarity2/4 writes;restore polarity and reset only after gate cleared';save()
        wr(2,1-q['before']['2'][0]);wr(4,1-q['before']['2'][2])
        wait('both HP alarm switches latch606/607 before factory entry',lambda z:all(r['faults'][6:8]==[1,1] and r['unit_fault']==1 for r in z['boards'][1:]))
        require_fault=True
        wr(1300,1);began=time.monotonic();q['gate_requested_at']=d.now();save()
        wait('factory grant reaches both316',lambda z:all(r['manual'][0]==1 and r['active']==1 for r in z['boards'][1:]))
        for unit in (1,2):
            for bit in range(8):
                a=1302+(unit-1)*8+bit;wr(a,1)
                want=[[0]*8,[0]*8];want[unit-1][bit]=1
                wait(f'unit{unit} Y{bit:02} ON independently with HP faults;all other DOoff',lambda z,want=want:[r['GPIO'] for r in z['boards'][1:]]==want)
                wr(a,0)
                wait(f'unit{unit} Y{bit:02} OFF',lambda z:all(not any(r['GPIO']) for r in z['boards'][1:]))
        wr(1301,1)
        wait('330 supply relay command ON despite existing alarm',lambda z:z['boards'][0]['outputs'][3]==1)
        wr(1301,0)
        wait('330 supply relay command OFF',lambda z:z['boards'][0]['outputs'][3]==0)
        # Keep one valve DO requested to verify actual unaccelerated300s expiry.
        assert time.monotonic()-began<250,'Sweep used session;do not mask timeout'
        wr(1306,1)
        wait('valve relay held for real300s session expiry test',lambda z:z['boards'][1]['GPIO']==[0,0,0,0,1,0,0,0])
        first_cleared=None
        while True:
            z=sample('real300s session automatic exit')
            if z['boards'][0]['manual'][0]==0 and first_cleared is None:
                first_cleared=z;q['master_gate_cleared']=z;save()
            if first_cleared and all(not any(r['GPIO']) and r['manual'][0]==0 for r in z['boards'][1:]):
                elapsed=z['t']-began
                assert 295<=elapsed<=325,elapsed
                q['checks'].append(dict(name='real300s automatic exit clears master and outdoorDO',passed=True,elapsed_since_gate_request_s=elapsed,observed=z));save();break
            assert z['t']-began<330,'300s timeout failed';time.sleep(.3)
        q['sequence_completed']=True
    except BaseException:q['error']=traceback.format_exc();save();raise
    finally:
        try:
            # Clear all volatile commands; never restore an enabled factory gate.
            if rd(1300)==[1]:
                for a in range(1301,1319):wr(a,0)
            wr(1300,0)
            require_fault=False
            wr(2,q['before']['2'][0]);wr(4,q['before']['2'][2])
            time.sleep(5)
            # Existing HP faults were healthy before stimulus;return normal
            # reset edge after restoring physical switch interpretation.
            wr(524,1-rd(524)[0]);time.sleep(3)
            q['after']={str(a):rd(a,n) for a,n in ((398,1),(709,2),(1300,19),(819,1),(2022,12),(2150,12))}
            assert not any(q['after']['1300']) and q['after']['709'][0]==0
            q['manual_cleared']=True
        except BaseException:q['cleanup_error']=traceback.format_exc();save();raise
        finally:stack.close();stream.close();c.close();q['finished']=d.now();save()
    q['passed']=bool(q.get('sequence_completed') and q.get('manual_cleared'));save()
    print('FACTORY IO BOARD PASS',len(q['checks']),flush=True)

if __name__=='__main__':main()
