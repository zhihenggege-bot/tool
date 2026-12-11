"""Five-minute read-only sequential capture of actual outdoor GPIO and fan causes.

No target-memory writes, resets, configuration changes, start/stop or simulation.
Probe faults remain recorded; never interpret a missing read as outputsOFF.
"""
import csv
import json
import struct
import time
import traceback
from pathlib import Path
from contextlib import ExitStack

import deploy_production_v1064_v1246_20261118 as d
from diagnose_manual_do_20261126 import BOARDS
from test_defrost_lifecycle_arm import Firmware

ROOT=d.R
DAY=ROOT/'测试证据/外机风机反复启停捕捉_20261201'
IMAGES={
 '330':ROOT/'.codex-tmp/pressure_polarity_v1085_20261201/PRODUCTION/PSC330_V10.85_PRODUCTION.axf',
 '316':ROOT/'.codex-tmp/s02_s04_v1084_v1260_20261201/PRODUCTION/PSC316_V12.60_PRODUCTION.axf'}


def main():
    DAY.mkdir(exist_ok=True)
    path=DAY/('连续捕捉_'+str(time.time_ns())+'.json')
    raw=path.with_suffix('.jsonl').open('x',encoding='utf-8',buffering=1)
    q=dict(started=d.now(),scope=__doc__,duration_seconds=300,transitions=[],errors=[],samples={},finished=False)
    def save():path.write_text(json.dumps(q,ensure_ascii=False,indent=2),encoding='utf-8')
    fw={k:Firmware(p) for k,p in IMAGES.items()}
    sy={k:v.symbols for k,v in fw.items()}
    previous={};connections=[]
    def mem(t,a,n):
        base=a&~3;count=(a-base+n+3)//4
        v=struct.pack('<'+'I'*count,*t.read_memory_block32(base,count))
        return v[a-base:a-base+n]
    def snap(info,t):
        name=info[0];kind='330' if name=='330' else '316';s=sy[kind]
        def variable(n):
            a,size=s[n];return mem(t,a,size)
        def array(n,width=1,signed=False):
            v=variable(n);return [int.from_bytes(v[i:i+width],'little',signed=signed) for i in range(0,len(v),width)]
        z=dict(at=d.now(),monotonic=time.monotonic(),probe=name,kind=kind,parameters={},symbols={})
        blocks=((0,500),(594,54),(700,26),(861,1),(888,8),(912,2),(1299,2)) if kind=='330' else ((0,500),(600,28),(700,30),(800,16),(1298,2),(1400,56))
        for a,n in blocks:
            v=mem(t,s['Parameter'][0]+2*a,2*n)
            z['parameters'].update({str(a+i):x for i,x in enumerate(struct.unpack('<'+'h'*n,v))})
        z['output']=array('output');z['tick']=int.from_bytes(variable('Systick_1ms'),'little')
        names=['UnitCommErr'] if kind=='330' else [
          'Comp','Fan','Four','AmbientLockout','AmbientWaitActive','UnitLevelFault','CompLevelFault','SysLevelFault',
          'OutdoorFanStage','OutdoorPrestartOwnsFans','OutdoorPrestartWasActive','OutdoorFanHandoverHold',
          'OutdoorFanRegulationStop','OutdoorFanNoCompSeconds','OutdoorTypeIHighStage',
          'OutdoorTypeIEnvHighCount','OutdoorTypeICondHighCount','OutdoorTypeIEnvLowCount','OutdoorTypeICondLowCount',
          'OutdoorFanRunSeconds','OutdoorFanStopSeconds','OutdoorFanRunTick','OutdoorFanStopTick',
          'OutdoorFanRunTickValid','OutdoorFanStopTickValid','OutdoorFanChangeTick','OutdoorFanChangeTickValid',
          'OutdoorFanTotalRun','CompRunTime','CompStopTime','FanRunTime','FanStopTime','FinTemp',
          'OutdoorCompPrepare','OutdoorCompPrepareTick','PSC316DefrostState','OnFanFlag']
        for n in names:
            if n in s:
                v=variable(n);z['symbols'][n]=dict(size=len(v),bytes=list(v))
        unit=0 if kind=='330' else z['parameters']['197'];z['unit']=unit
        for write,label in ((True,'command'),(False,'feedback')):
            size,fields=fw[kind].structs['UNIT_STATUS_STRU_'+('Write' if write else 'Read')]
            base=s['UnitWriteStatus' if write else 'UnitReadStatus'][0]
            z[label]={}
            for u in ((1,2) if kind=='330' else (unit,)):
                wanted=('CompControl','CompWorkMode','DefrostSignal','TempType') if write else ('CompStatus','CompWorkMode','DefrostSignal','Status1')
                z[label][str(u)]={n:list(mem(t,base+u*size+fields[n],4)) for n in wanted if n in fields}
        if kind=='316':
            pb=t.read32(0x40010c0c);pd=t.read32(0x4001140c)
            z['gpio']=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)]
        z['capture_seconds']=time.monotonic()-z['monotonic'];return z
    try:
        with ExitStack() as stack:
            for info in BOARDS:
                ss=d.ConnectHelper.session_with_chosen_probe(unique_id=info[1],target_override=info[2],
                   options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':100000})
                ss.open();stack.callback(ss.close);connections.append((info,ss.target))
            deadline=time.monotonic()+300;notice=0;save()
            while time.monotonic()<deadline:
                for info,t in connections:
                    try:
                        z=snap(info,t)
                    except BaseException:
                        event=dict(at=d.now(),probe=info[0],error=traceback.format_exc())
                        q['errors'].append(event);raw.write(json.dumps(dict(capture_error=event))+'\n');save();raise
                    raw.write(json.dumps(z,separators=(',',':'))+'\n')
                    q['samples'][info[0]]=q['samples'].get(info[0],0)+1
                    if z['kind']=='316':
                        key=info[0];old=previous.get(key)
                        if old is None or z['gpio']!=old['gpio']:
                            event=dict(at=z['at'],unit=z['unit'],before=old['gpio'] if old else None,
                              after=z['gpio'],previous_at=old['at'] if old else None,
                              affected_outputs=[i for i,(a,b) in enumerate(zip(old['gpio'],z['gpio'])) if a!=b] if old else [],
                              parameters=z['parameters'],symbols=z['symbols'],command=z['command'])
                            q['transitions'].append(event);save()
                            print('GPIO CHANGE',z['at'],'unit',z['unit'],'before',event['before'],'after',z['gpio'],flush=True)
                        previous[key]=z
                if time.monotonic()-notice>25:
                    print('CAPTURING',d.now(),'remaining',round(deadline-time.monotonic()),'seconds','transitions',len(q['transitions']),flush=True)
                    notice=time.monotonic();save()
                time.sleep(.15)
            q['finished']=True
    except BaseException:
        q['error']=traceback.format_exc();raise
    finally:
        q['ended']=d.now();save();raw.close()
    print('READONLY CAPTURE COMPLETE',path,flush=True)


if __name__=='__main__':main()
