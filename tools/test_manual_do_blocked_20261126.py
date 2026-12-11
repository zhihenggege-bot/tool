"""Normal Modbus commands verify the current fault blocks manual DOs.
No flashing, pressure stimulus, output forcing or protection changes.
"""
import json
import struct
import time
import traceback
from contextlib import ExitStack
from pathlib import Path
import diagnose_manual_do_20261126 as x
d=x.d

def main():
    x.DAY.mkdir(parents=True,exist_ok=True)
    dest=x.DAY/('blocked_commands_'+str(time.time_ns())+'.json')
    log=dict(started=d.now(),passed=False,scope='normal Modbus manual commands under existing physical sensor fault; no protection bypass, no reset, no firmware changes',writes=[],checks=[],samples=[])
    def save():dest.write_text(json.dumps(log,ensure_ascii=False,indent=2),encoding='utf8')
    c=d.client()
    def rd(a,n=1):return c.read_holding_registers(1,a,n)
    def wr(a,v):
        assert a==1300 or 1302<=a<=1317
        log['writes'].append(dict(at=d.now(),address=a,value=v));save()
        c.write_single_register(1,a,v)
    try:
        log['before']={str(a):rd(a,n) for a,n in ((398,1),(709,2),(1300,19),(2022,12),(2150,12),(819,1))};save()
        assert log['before']['398']==[0] and log['before']['709'][0]==0
        assert not any(log['before']['1300'][1:]),'Existing active manual commands: preserve and diagnose separately'
        with ExitStack() as stack:
            boards=[]
            for label,uid,target,stem in x.BOARDS[1:]:
                ss=stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}))
                image=x.IMAGES/(stem+'.hex');d.verify(ss.target,image)
                boards.append((ss.target,d.symbols(image.with_suffix('.axf')),label))
            def sample(label):
                z=dict(at=d.now(),t=time.monotonic(),label=label,master=rd(1300,19),state=rd(709,2),alarm=rd(819),boards=[])
                for t,sy,name in boards:
                    pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
                    z['boards'].append(dict(board=name,manual=x.read_params(t,sy,1300,10),faults=x.read_params(t,sy,600,28),
                        comp_fault=x.read_params(t,sy,800,2),ambient_lockout=t.read8(sy['AmbientLockout']),unit_fault=t.read8(sy['UnitLevelFault']),
                        pressure=x.read_params(t,sy,1443,4),ADC=list(struct.unpack('<4H',bytes(t.read_memory_block8(sy['AD_Val'],8)))),
                        GPIO=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)]))
                log['samples'].append(z);save()
                assert z['state'][0]==0,'Unexpected normal start'
                assert all(q['faults'][10:12]==[1,1] and q['unit_fault']==1 for q in z['boards']),'Fault prerequisite changed'
                assert all(not any(q['GPIO']) for q in z['boards']),'Unexpected output;clear manual commands'
                return z
            sample('original fault baseline')
            # Restart only the temporary debug gate; no alarms are reset.
            wr(1300,0);time.sleep(.4);wr(1300,1)
            for unit in range(2):
                start=1302+8*unit
                for circuit in range(2):
                    wr(start+2,1) # fan1 request, still blocked by existing unit fault
                    wr(start+circuit,1)
                    label=f'unit{unit+1} compressor{circuit+1} and fan1 manual request received but protection blocks outputs'
                    deadline=time.monotonic()+22;seen=0
                    while True:
                        z=sample(label);q=z['boards'][unit]
                        if q['manual'][0]==1 and q['manual'][2+circuit]==1 and q['manual'][4]==1:
                            seen+=1
                            if seen>=3:break
                        else:seen=0
                        assert time.monotonic()<deadline,('manual delivery timeout',z)
                        time.sleep(.25)
                    log['checks'].append(dict(name=label,passed=True,observed_at=z['at'],master_address=start+circuit,received=q['manual'],GPIO=q['GPIO'],faults610_611=q['faults'][10:12],ambient_lockout=q['ambient_lockout'],unit_fault=q['unit_fault']));save()
                    wr(start+circuit,0);wr(start+2,0)
                    print('PASS',label,flush=True)
            log['sequence_completed']=True
    except BaseException:log['error']=traceback.format_exc();save();raise
    finally:
        try:
            for a in range(1302,1318):wr(a,0)
            wr(1300,0)
            deadline=time.monotonic()+15
            while True:
                z={str(a):rd(a,n) for a,n in ((398,1),(709,2),(1300,19),(819,1),(2022,12),(2150,12),(1555,2),(1625,2))}
                log['after']=z;save()
                if not any(z['1300']) and z['709'][0]==0:break
                assert time.monotonic()<deadline,'manual clear timeout';time.sleep(.3)
            log['manual_cleared']=True
        except BaseException:log['cleanup_error']=traceback.format_exc();save();raise
        finally:c.close();log['finished']=d.now();save()
    log['passed']=bool(log.get('sequence_completed') and log.get('manual_cleared'));save()
    print('EVIDENCE',dest,'PASS',len(log['checks']),flush=True)

if __name__=='__main__':main()
