"""Observe live cooling eligibility. SWD attach/read only, no reset or writes."""
import json
import struct
import time
from pathlib import Path
import deploy_production_v1064_v1246_20261118 as d
from test_defrost_lifecycle_arm import Firmware

ROOT=Path(__file__).resolve().parents[1]
AXF=ROOT/'.codex-tmp/valveboard_gate_v1081_20261126/PRODUCTION/PSC330_V10.81_PRODUCTION.axf'
DAY=ROOT/'测试证据/当前制冷未工作查询_20261126'

def main():
    fw=Firmware(AXF)
    names=('Systick_1ms','PSC316SetValid','PSC316SetOkCount','PSC316StatusOkCount',
           'PSC316UnitLastRespTick','UnitCommErr','CompMinStopCount','ReadBackFlag',
           'PSC316PollRound','PSC316VersionRequestPending','SendParaAddr3','ModuleNum',
           'PSC316BusUnit','PSC316BusActive','PSC316BusAddress','PSC316BusFunction',
           'PSC316BusTick','PSC316CtrlShadowValid','PSC316PollResume','PSC316PollPreempted')
    layout={n:fw.symbols[n] for n in names if n in fw.symbols}
    DAY.mkdir(exist_ok=True,parents=True)
    dest=DAY/('trace_'+str(time.time_ns())+'.jsonl')
    with d.ConnectHelper.session_with_chosen_probe(unique_id='50FF73067289515145451367',target_override='stm32f407ze',options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}) as ss, dest.open('w',encoding='utf8') as out:
        start=time.monotonic();last=None;rows=0
        while time.monotonic()-start<95:
            v={n:bytes(ss.target.read_memory_block8(a,s)) for n,(a,s) in layout.items()}
            q={'at':d.now(),'raw':{n:b.hex() for n,b in v.items()}}
            q['tick']=int.from_bytes(v['Systick_1ms'],'little')
            q['comm']=list(struct.unpack('<18H',v['UnitCommErr']))[1:5]
            q['settings']=list(v['PSC316SetValid'])
            q['minstop']=list(struct.unpack('<70I',v['CompMinStopCount']))[6:10]
            q['response_age']=[q['tick']-x for x in struct.unpack('<4Q',v['PSC316UnitLastRespTick'])]
            out.write(json.dumps(q,ensure_ascii=False)+'\n');out.flush();rows+=1
            state=(q['comm'],q['settings'],[x//10 for x in q['minstop']])
            if state!=last:
                print(json.dumps({k:q[k] for k in ('at','tick','comm','settings','minstop','response_age')},ensure_ascii=True),flush=True);last=state
            time.sleep(.08)
    print('EVIDENCE',dest,'rows',rows,flush=True)

if __name__=='__main__':main()
