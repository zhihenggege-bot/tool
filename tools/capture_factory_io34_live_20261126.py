"""Read-only SWD/GPIO capture alongside serial tests. Never halts or resets."""
import json
import time
import struct
from contextlib import ExitStack
import deploy_production_v1064_v1246_20261118 as d
from build_factory_io34_20261126 import OUT,DAY
from diagnose_manual_do_20261126 import BOARDS,read_params

def main():
    folder=DAY/'当前3和4号补测';path=folder/'GPIO连续抓取_attempt2.jsonl';summary=folder/'GPIO连续抓取索引_attempt2.json';assert not path.exists()
    q=dict(started=d.now(),read_only=True,boards=[],samples=0,events=[],finished=None);last=None;notice=0
    def save():summary.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    with ExitStack() as stack:
        boards=[]
        for label,uid,target,_ in BOARDS:
            ss=stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}))
            image=OUT/('PRODUCTION/PSC330_V10.79_PRODUCTION.hex' if label=='330' else 'PRODUCTION/PSC316_V12.58_PRODUCTION.hex');t=ss.target;sy=d.symbols(image.with_suffix('.axf'))
            row=dict(board=label,verified_bytes=d.verify(t,image));boards.append((label,t,sy));q['boards'].append(row);save()
        start=time.monotonic()
        with path.open('x',encoding='utf8',buffering=1) as stream:
            while time.monotonic()-start<1200 and not (folder/'停止只读抓取.flag').exists():
                z=dict(at=d.now(),t=time.monotonic(),boards=[])
                for label,t,sy in boards:
                    row=dict(board=label,gate=read_params(t,sy,1300,1)[0],tick=int.from_bytes(bytes(t.read_memory_block8(sy['Systick_1ms'],8)),'little'))
                    if label=='330':
                        row.update(commands=read_params(t,sy,2892,16),io=[read_params(t,sy,1740,1)[0],read_params(t,sy,1810,1)[0]],
                            online=[read_params(t,sy,1968,1)[0],read_params(t,sy,2016,1)[0]],faults=read_params(t,sy,594,4),unit_comm=list(struct.unpack('<5H',bytes(t.read_memory_block8(sy['UnitCommErr'],10)))),
                            last_response=list(t.read_memory_block32(sy['PSC316UnitLastRespTick'],8)),state=read_params(t,sy,709,1)[0])
                    else:
                        pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
                        row.update(station=read_params(t,sy,197,1)[0],dip=read_params(t,sy,502,2),commands=read_params(t,sy,1302,8),
                            GPIO=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)],output=list(t.read_memory_block8(sy['output'],8)),
                            IO1470=read_params(t,sy,1470,1)[0],active=t.read8(sy['FactoryIOActive']),blocked=t.read8(sy['FactoryIOBlocked']),
                            frame_at=int.from_bytes(bytes(t.read_memory_block8(sy['FactoryIOFrameAt'],8)),'little'),start_at=int.from_bytes(bytes(t.read_memory_block8(sy['FactoryIOStartedAt'],8)),'little'),
                            type_fan=read_params(t,sy,165,2),faults=read_params(t,sy,600,28),requests=read_params(t,sy,1400,12))
                    z['boards'].append(row)
                stream.write(json.dumps(z,ensure_ascii=False,separators=(',',':'))+'\n');q['samples']+=1
                sig=[(r['gate'],r.get('GPIO'),r.get('unit_comm'),r.get('io')) for r in z['boards']]
                if sig!=last:q['events'].append(z);save();last=sig
                if z['t']-notice>25:print('GPIO TRACE',[(r.get('station'),r['gate'],r.get('GPIO'),r.get('io')) for r in z['boards']],flush=True);notice=z['t'];save()
                time.sleep(.06)
    q['finished']=d.now();save();print('READ ONLY CAPTURE FINISHED',q['samples'],flush=True)

if __name__=='__main__':main()
