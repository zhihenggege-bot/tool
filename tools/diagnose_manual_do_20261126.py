"""Read-only running-target capture; no resets or target-memory writes."""
import json
import struct
import time
from pathlib import Path
from contextlib import ExitStack
import deploy_production_v1064_v1246_20261118 as d

R=Path(__file__).resolve().parents[1]
IMAGES=R/'.codex-tmp/pressure_by_type_v1077_v1257_20261125/PRODUCTION'
DAY=R/'测试证据/手动压机DO诊断_20261126'
BOARDS=(('330','50FF73067289515145451367','stm32f407ze','PSC330_V10.77_PRODUCTION'),
        ('316_WJ1','56FF6E065067545548562587','stm32f103rc','PSC316_V12.57_PRODUCTION'),
        ('316_WJ2','30FF71064E4B323247481843','stm32f103rc','PSC316_V12.57_PRODUCTION'))

def read_params(t,sy,a,n):
    return list(struct.unpack('<'+'h'*n,bytes(t.read_memory_block8(sy['Parameter']+2*a,2*n))))

def sample(t,sy,label):
    blocks=((1,1),(38,6),(99,9),(163,7),(236,1),(248,1),(250,8),(388,1),(398,1),(594,40),(700,15),(800,30),(861,1),(914,10),(1297,3),(1300,19),(1331,19),(1400,22),(2622,18)) if label=='330' else ((1,1),(38,6),(99,9),(115,6),(165,29),(600,28),(700,28),(800,2),(1297,3),(1300,10),(1400,22),(1440,15))
    q=dict(at=d.now(),board=label,parameters={str(a):read_params(t,sy,a,n) for a,n in blocks},symbols={})
    for name in ('AmbientLockout','AmbientWaitActive','UnitLevelFault','CompLevelFault','SysLevelFault','Y00','Y01','Y02','Y03','Y04','Y05','Y06','Y07','DA0value','DA1value','input','SensorStatus','Comp','Four','Fan','Systick_1ms','AmbientPermitTiming','AmbientPermitTick','handCount'):
        if name not in sy: continue
        size=8 if name in ('Systick_1ms',) else 10 if name in ('AmbientPermitTiming',) else 40 if name=='AmbientPermitTick' else 8 if name=='input' else 28 if name=='SensorStatus' else 4 if name in ('DA0value','DA1value','handCount') else 2 if name in ('Comp','Four','Fan','CompLevelFault','SysLevelFault') else 1
        raw=bytes(t.read_memory_block8(sy[name],size))
        q['symbols'][name]=list(raw) if size not in (1,4,8) or name=='input' else int.from_bytes(raw,'little')
    if label!='330':
        pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
        q['GPIO']=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)]
    return q

def main():
    DAY.mkdir(parents=True,exist_ok=True)
    dest=DAY/('readonly_'+str(time.time_ns())+'.json')
    report=dict(started=d.now(),scope='read only; attach without reset; no target writes',boards=[],samples=[])
    with ExitStack() as stack:
        attached=[]
        for label,uid,target,stem in BOARDS:
            ss=stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}))
            image=IMAGES/(stem+'.hex');sy=d.symbols(image.with_suffix('.axf'))
            verified=d.verify(ss.target,image)
            report['boards'].append(dict(board=label,image_sha256=d.sha(image),verified_bytes=verified))
            attached.append((ss.target,sy,label))
        for _ in range(3):
            rows=[sample(*a) for a in attached];report['samples'].append(rows)
            print(json.dumps(rows,ensure_ascii=True),flush=True)
            time.sleep(.6)
    report['finished']=d.now();dest.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print('EVIDENCE',str(dest),flush=True)

if __name__=='__main__':main()
