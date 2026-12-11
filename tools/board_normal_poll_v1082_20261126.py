"""Real3/4 normal transport, loss/recovery, factory transition and cooling DOs."""
import json
import struct
import time
import traceback
from contextlib import ExitStack
import deploy_production_v1064_v1246_20261118 as d
from deploy_valveboard_gate_v1081_20261126 import config
from build_normal_poll_v1082_20261126 import OUT,DAY,inventory
from diagnose_manual_do_20261126 import BOARDS,read_params
from test_defrost_lifecycle_arm import Firmware

def main():
    folder=DAY/'板测_2';folder.mkdir();path=folder/'结果.json'
    stream=(folder/'原始同步采样.jsonl').open('x',encoding='utf8',buffering=1)
    q=dict(started=d.now(),passed=False,checks=[],writes=[],events=[],scope='normalHMI330->316;DIP3/4;GPIO register evidence; load isolation confirmed earlier; only CPUhalt while allDOoff for actualUARTabsence')
    c=d.client();stack=ExitStack();boards=[];last=None;notice=0;paused=None;debug=None
    def save():path.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    def wr(a,v):q['writes'].append(dict(at=d.now(),t=time.monotonic(),address=a,value=v));save();c.write_single_register(1,a,v)
    def sample(label):
        nonlocal last,notice
        z=dict(at=d.now(),t=time.monotonic(),label=label,boards=[])
        for t,sy,name,fw in boards:
            r=dict(board=name,tick=int.from_bytes(bytes(t.read_memory_block8(sy['Systick_1ms'],8)),'little'),gate=read_params(t,sy,1300,1)[0])
            if name=='330':
                r.update(state=read_params(t,sy,700,11),request=read_params(t,sy,398,1)[0],mode=read_params(t,sy,236,1)[0],count=read_params(t,sy,388,1)[0],
                    comm=list(struct.unpack('<18H',bytes(t.read_memory_block8(sy['UnitCommErr'],36))))[1:5],settings=list(t.read_memory_block8(sy['PSC316SetValid'],4)),
                    last_response=list(struct.unpack('<4Q',bytes(t.read_memory_block8(sy['PSC316UnitLastRespTick'],32)))),
                    minstop=list(struct.unpack('<4I',bytes(t.read_memory_block8(sy['CompMinStopCount']+24,16)))),
                    minrun=list(struct.unpack('<4I',bytes(t.read_memory_block8(sy['CompMinRunCount']+24,16)))),
                    output=list(t.read_memory_block8(sy['output'],16)),AO=read_params(t,sy,914,10),EEV=read_params(t,sy,1145,16),
                    ambient=read_params(t,sy,1290,4),wait=read_params(t,sy,258,1)[0],room_target=read_params(t,sy,738,2),PID=read_params(t,sy,880,2),
                    release=list(t.read_memory_block8(sy['FIOReleaseNeeded'],4)),IOvalid=read_params(t,sy,2908,4),units=[])
                for u in (3,4):
                    rs,ro=fw.structs['UNIT_STATUS_STRU_Read'];ws,wo=fw.structs['UNIT_STATUS_STRU_Write']
                    get=lambda base,offs:list(struct.unpack('<2h',bytes(t.read_memory_block8(base+offs,4))))
                    r['units'].append(dict(unit=u,status=get(sy['UnitReadStatus']+u*rs,ro['CompStatus']),request=get(sy['UnitWriteStatus']+u*ws,wo['CompControl'])))
            else:
                pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
                r.update(station=read_params(t,sy,197,1)[0],GPIO=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)],
                    output=list(t.read_memory_block8(sy['output'],8)),requests=read_params(t,sy,1400,14),status=read_params(t,sy,1420,10),faults=read_params(t,sy,600,28),
                    AO=list(struct.unpack('<2H',bytes(t.read_memory_block8(sy['DA'],4)))),type_fan=read_params(t,sy,165,2),blocked=t.read8(sy['FactoryIOBlocked']))
            z['boards'].append(r)
        stream.write(json.dumps(z,ensure_ascii=False,separators=(',',':'))+'\n')
        a=z['boards'][0];sig=(a['state'],a['comm'],a['settings'],[(r.get('GPIO'),r.get('AO'),r.get('requests')) for r in z['boards'][1:]])
        if sig!=last:q['events'].append(z);save();last=sig
        if z['t']-notice>=25:
            print('TRACE',label,'step',a['state'][9],'comm',a['comm'],'stop',a['minstop'],'run',a['minrun'],'DO',[(r['station'],r['GPIO']) for r in z['boards'][1:]],flush=True);notice=z['t']
        return z
    def unit(z,u):return next(r for r in z['boards'][1:] if r['station']==u)
    def wait(label,fn,timeout=40,stable=.25):
        end=time.monotonic()+timeout;since=None
        while True:
            z=sample(label)
            if fn(z):
                if since is None:since=z['t']
                if z['t']-since>=stable:q['checks'].append(dict(name=label,passed=True,observed=z));save();print('PASS',label,flush=True);return z
            else:since=None
            assert time.monotonic()<end,('timeout',label,z);time.sleep(.08)
    def normal(z):return z['boards'][0]['gate']==0 and z['boards'][0]['comm'][2:]==[0,0] and z['boards'][0]['settings'][2:]==[1,1]
    def stopped(z):return z['boards'][0]['request']==0 and z['boards'][0]['state'][9]==0 and all(not any(r['GPIO'][:2]) for r in z['boards'][1:])
    def clear():
        wr(1300,0)
        return wait('factory clear actualGPIO off',lambda z:all(r['gate']==0 and not any(r['GPIO']) and r['blocked']==0 for r in z['boards'][1:]),timeout=40)
    def hold_normal(label,seconds):
        rows=[];end=time.monotonic()+seconds
        while time.monotonic()<end:
            z=sample(label);assert normal(z),('false normal communication failure',z)
            rows.append(z);time.sleep(.08)
        return rows
    try:
        assert json.loads((DAY/'deployment.json').read_text('utf8'))['passed']
        q['source_inventory']=inventory();q['config_before']=config(c);q['before']=d.snap(c);save()
        assert q['before']['398']==[0] and q['before']['700'][9]==0 and q['before']['1300']==[0] and q['config_before']['388']==4
        for name,uid,target,_ in BOARDS:
            ss=stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}))
            image=OUT/('PRODUCTION/PSC330_V10.82_PRODUCTION.hex' if name=='330' else 'PRODUCTION/PSC316_V12.58_PRODUCTION.hex')
            d.verify(ss.target,image);fw=Firmware(image.with_suffix('.axf'));boards.append((ss.target,{n:v[0] for n,v in fw.symbols.items()},name,fw))
        q['outdoor_config_before']={name:dict(settings=read_params(t,sy,165,33),ambient=read_params(t,sy,1298,1),eev=read_params(t,sy,18,11)) for t,sy,name,fw in boards[1:]}
        baseline=wait('normal online3/4 settings ready',normal,timeout=35)
        assert sorted(r['station'] for r in baseline['boards'][1:])==[3,4]
        # Gate transition regression using valve relays only, compressors off.
        clear();wr(1300,1);wr(2896,1);wr(2905,1)
        def inspect_on(z):return unit(z,3)['GPIO']==[0,0,0,0,1,0,0,0] and unit(z,4)['GPIO']==[0,0,0,0,0,1,0,0] and z['boards'][0]['IOvalid'][2:]==[1,1]
        wait('factory3/4 GPIO and validfeedback',inspect_on)
        for trial in range(3):
            wr(1300,0);wr(1300,1);wr(2896,1);wr(2905,1)
            wait(f'rapid gate0/1 trial{trial+1} exits before reentry',lambda z:inspect_on(z) and z['boards'][0]['release'][2:]==[0,0])
        clear();wait('return to real normal logic',normal)
        # True single-station absence while all DOs are off. No station changes.
        slave=next(b for b in boards[1:] if read_params(b[0],b[1],197,1)[0]==3)
        t=slave[0];debug=t.read32(0xE0042004);t.write32(0xE0042004,debug|0x300);t.halt();paused=t
        q['loss_began']=sample('station3 CPU paused noUARTresponse');save()
        wait('true3 loss marks596, healthy4 staysonline',lambda z:z['boards'][0]['comm'][2:]==[1,0] and z['boards'][0]['settings'][2]==0 and z['boards'][0]['minstop'][:2]==[0,0],timeout=12)
        t.resume();paused=None;t.write32(0xE0042004,debug);debug=None
        recovered=wait('station3 automatically reacquired withfreshsettings',normal,timeout=20)
        q['recovered']=recovered;save()
        rows=hold_normal('real minimumstop120s continuous observation',135)
        assert min(rows[-1]['boards'][0]['minstop'])>=120,('minimumstop didnotadvance',rows[-1])
        q['continuous_normal']=dict(seconds=135,samples=len(rows),false_comm_samples=0,final_stop=rows[-1]['boards'][0]['minstop']);save()
        # Real configured cooling. Keep all timing, sensor, enable parameters.
        assert q['config_before']['236']==0
        wr(398,1);q['start_written']=q['writes'][-1];save()
        wait('normal cooling enters run',lambda z:normal(z) and z['boards'][0]['request']==1 and z['boards'][0]['state'][9]==2,timeout=280)
        q['four_compressors_on']=wait('all four actual compressor GPIO ON',lambda z:normal(z) and all(r['GPIO'][:2]==[1,1] for r in z['boards'][1:]),timeout=260)
        hold_normal('loaded no false communication failure',25)
        wr(398,0);q['stop_written']=q['writes'][-1];save()
        q['stop_complete']=wait('normal unloading and indoor stop complete',stopped,timeout=420)
        hold_normal('normal stopped remains online',10)
        q['sequence_completed']=True
    except BaseException:q['error']=traceback.format_exc();save();raise
    finally:
        try:
            if paused is not None:paused.resume();paused.write32(0xE0042004,debug);paused=None
            wr(398,0)
            if boards:
                q['cleanup']=wait('final normalstop complete',stopped,timeout=420)
                if q['cleanup']['boards'][0]['gate']:clear()
            q['config_after']=config(c)
            ignore={1,107,115,118,119,166,167,259,373}
            q['unexpected_config_changes']={a:[v,q['config_after'][a]] for a,v in q['config_before'].items() if q['config_after'][a]!=v and int(a) not in ignore}
            assert not q['unexpected_config_changes'],q['unexpected_config_changes']
            q['outdoor_config_after']={name:dict(settings=read_params(t,sy,165,33),ambient=read_params(t,sy,1298,1),eev=read_params(t,sy,18,11)) for t,sy,name,fw in boards[1:]}
            assert q['outdoor_config_after']==q['outdoor_config_before']
            assert inventory()==q['source_inventory'];q['restored']=True
        except BaseException:q['cleanup_error']=traceback.format_exc();save();raise
        finally:
            stack.close();c.close();stream.close();q.update(finished=d.now(),passed=bool(q.get('sequence_completed') and q.get('restored')));save()
    print('BOARD NORMAL POLL AND COOLING PASS',len(q['checks']),flush=True)

if __name__=='__main__':main()
