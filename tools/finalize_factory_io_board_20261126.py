"""Finish normal reset after restored switch polarities have reached both316."""
import json
import time
from contextlib import ExitStack
import deploy_production_v1064_v1246_20261118 as d
from build_factory_io_20261126 import OUT,DAY
from diagnose_manual_do_20261126 import BOARDS,read_params

def main():
    path=DAY/'board_final_audit.json';assert not path.exists()
    original=json.loads((DAY/'board_DO_sweep_attempt2.json').read_text('utf8'));assert original['passed']
    q=dict(started=d.now(),passed=False,samples=[],writes=[])
    save=lambda:path.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    c=d.client()
    try:
        with ExitStack() as stack:
            bs=[]
            for label,uid,target,_ in BOARDS[1:]:
                ss=stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}))
                bs.append((ss.target,d.symbols(OUT/'PRODUCTION/PSC316_V12.58_PRODUCTION.axf')))
            def sample():
                z=dict(at=d.now(),master={str(a):c.read_holding_registers(1,a,n) for a,n in ((2,4),(524,1),(398,1),(709,2),(1300,19),(819,1),(2022,28),(2150,28))},outdoor=[])
                for t,sy in bs:
                    pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
                    z['outdoor'].append(dict(polarity=read_params(t,sy,2,4),adjusted_raw=[t.read8(sy['X_00']),t.read8(sy['X_02'])],faults=read_params(t,sy,600,28),GPIO=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)]))
                q['samples'].append(z);save()
                assert not any(z['master']['1300']) and z['master']['709'][0]==0 and all(not any(r['GPIO']) for r in z['outdoor'])
                return z
            deadline=time.monotonic()+40
            while True:
                z=sample()
                if all(r['polarity']==original['before']['2'] and r['adjusted_raw']==[0,0] for r in z['outdoor']):break
                assert time.monotonic()<deadline,'Switch interpretation not restored';time.sleep(.4)
            value=1-c.read_holding_registers(1,524,1)[0]
            c.write_single_register(1,524,value);q['writes'].append(dict(at=d.now(),address=524,value=value));save()
            deadline=time.monotonic()+35
            while True:
                z=sample()
                if all(r['faults'][6:8]==[0,0] for r in z['outdoor']) and all(z['master'][str(a)][6:8]==[0,0] for a in (2022,2150)):break
                assert time.monotonic()<deadline,'Reset did not clear simulated HP alarms';time.sleep(.4)
            q.update(after=z['master'],final_outdoor=z['outdoor'],passed=True,finished=d.now());save()
            print('FINAL BOARD AUDIT PASS', 'Y05',z['master']['819'],'outdoor faults',[[600+i for i,v in enumerate(r['faults']) if v] for r in z['outdoor']],flush=True)
    finally:c.close()

if __name__=='__main__':main()
