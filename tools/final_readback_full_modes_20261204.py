"""Independent, read-only final stop and changed-parameter verification."""
import json
import time
from contextlib import ExitStack
import board_full_modes_20261204 as run

def main():
    D=run.DAY;p=max(D.glob('板测_*.json'));previous=json.loads(p.read_text('utf8'))
    assert previous.get('restored') and previous.get('execution_completed'),previous.get('error')
    q=dict(started=run.d.now(),source=p.name,snapshots=[],passed=False)
    path=D/'独立最终停机及参数复读.json'
    with ExitStack() as stack:
        c=run.d.client();stack.callback(c.close);boards={}
        for name,uid,target in [('330','50FF73067289515145451367','stm32f407ze')]+run.base.BOARDS:
            ss=stack.enter_context(run.d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,
                options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000}))
            boards[name]=ss.target
        sy330=run.d.symbols(run.base.I.with_suffix('.axf'));sy316=run.d.symbols(run.base.O.with_suffix('.axf'))
        original={}
        for w in previous['writes']:
            if w['address']!=398:original.setdefault(w['address'],w['before'])
        deadline=time.monotonic()+135
        while True:
            shadows={'330':{str(a):boards['330'].read16(sy330['Old_Parameter']+2*a)
                for a in original if a<500}}
            shadows.update({name:{str(a):t.read16(sy316['Old_Parameter']+2*a) for a in (334,346,493)}
                for name,t in boards.items() if name!='330'})
            equal=all(shadows['330'][str(a)]==v for a,v in original.items() if a<500) and all(
                all(v==0 for v in shadows[name].values()) for name in shadows if name!='330')
            q.setdefault('saved_parameter_shadow_reads',[]).append(dict(at=run.d.now(),values=shadows,equal=equal))
            path.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
            if equal:break
            assert time.monotonic()<deadline,('restored settings not confirmed in saved shadows',shadows)
            print('WAITING FOR ORIGINAL PARAMETER SAVE',run.d.now(),flush=True);time.sleep(5)
        for n in range(3):
            row=dict(at=run.d.now(),hmi={str(a):c.read_holding_registers(1,a,count) for a,count in
                [(398,1),(709,2),(861,1),(1298,3),(1153,8),(2598,4),(2622,18)]},outdoor={},changed={})
            for a,v in original.items():
                actual=c.read_holding_registers(1,a,1)[0]
                row['changed'][str(a)]=dict(original=v,actual=actual,equal=v==actual)
            for name,t in boards.items():
                if name=='330':continue
                sy=run.d.symbols(run.base.O.with_suffix('.axf'));pa=sy['Parameter']
                row['outdoor'][name]=dict(gpio=run.base.gpio(t),
                    eev_coil_GPIO_ODR={'PB':t.read32(0x40010c0c),'PC':t.read32(0x4001100c),'PD':t.read32(0x4001140c)},
                    parameters={str(a):t.read16(pa+2*a) for a in (197,334,346,805,806,809,810,1501,1586)},
                    alarms=run.normal.Bench.words(t,pa+2*600,28),
                    unit_latch=t.read8(sy['OutdoorAllCompFaultLatched']))
            si=run.d.symbols(run.base.I.with_suffix('.axf'));ti=boards['330']
            row['indoor_outputs']=list(run.normal.Bench.mem(ti,si['output'],24))
            row['indoor_AO']=run.normal.Bench.words(ti,si['DA'],10)
            row['passed']=all(v['equal'] for v in row['changed'].values()) and all(
                row['hmi'][str(a)]==[0] for a in (398,861)) and row['hmi']['709']==[0,0] and \
                row['hmi']['1298']==[300,0,0] and row['hmi']['2598']==[0]*4 and row['hmi']['1153']==[0]*8 and all(
                not any(v['gpio'][:6]) and not any(v['alarms']) and v['unit_latch']==0 and
                all(v['parameters'][str(a)]==0 for a in (334,346,805,806,809,810,1501,1586))
                for v in row['outdoor'].values())
            q['snapshots'].append(row);path.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
            assert row['passed'],row
            print('INDEPENDENT FINAL READ',row['at'],'PASS',flush=True)
            if n<2:time.sleep(5)
    q.update(passed=True,finished=run.d.now());path.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')

if __name__=='__main__':main()
