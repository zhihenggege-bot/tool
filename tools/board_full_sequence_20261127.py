"""Capture one complete normal cooling start/stop, including EEV and all DO/AO.
Only HMI mutations: normal330[398]=1 then0. No station/settings changes.
"""
import json
import struct
import time
import traceback
import argparse
from contextlib import ExitStack
import deploy_production_v1064_v1246_20261118 as d
from build_normal_poll_v1082_20261126 import OUT,inventory
from deploy_valveboard_gate_v1081_20261126 import config
from diagnose_manual_do_20261126 import BOARDS,read_params
from test_defrost_lifecycle_arm import Firmware

R=OUT.parents[1]
DAY=R/'测试证据/完整启停补测_20261127'

def main():
    global DAY
    ap=argparse.ArgumentParser();ap.add_argument('--attempt',default='1');args=ap.parse_args()
    if args.attempt!='1':DAY=DAY.with_name(DAY.name+'_第'+args.attempt+'轮')
    DAY.mkdir();path=DAY/'结果.json';stream=(DAY/'原始同步采样.jsonl').open('x',encoding='utf8',buffering=1)
    q=dict(started=d.now(),scope='Complete normal cooling start/stop; allDO/AO and EEV; only398=1/0 writes; no config/station/sensor/firmware writes',passed=False,writes=[],checks=[],events=[])
    stack=ExitStack();c=d.client();boards=[];last=None;notice=0;stop_sent=False
    def save():path.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    def wrstop():
        nonlocal stop_sent
        z=dict(at=d.now(),t=time.monotonic(),address=398,value=0)
        q['writes'].append(z);save();c.write_single_register(1,398,0);stop_sent=True
        q['stop_written']=z;save()
    def sample(label):
        nonlocal last,notice
        z=dict(at=d.now(),t=time.monotonic(),label=label,boards=[])
        for t,sy,name,fw in boards:
            u64=lambda n:int.from_bytes(bytes(t.read_memory_block8(sy[n],8)),'little')
            r=dict(board=name,read_at=d.now(),read_t=time.monotonic(),tick=u64('Systick_1ms'),gate=read_params(t,sy,1300,1)[0])
            if name=='330':
                r.update(request=read_params(t,sy,398,1)[0],state=read_params(t,sy,700,11),mode=read_params(t,sy,236,1)[0],
                    comm=read_params(t,sy,594,4),settings=list(t.read_memory_block8(sy['PSC316SetValid'],4)),
                    last_response=list(struct.unpack('<4Q',bytes(t.read_memory_block8(sy['PSC316UnitLastRespTick'],32)))),
                    stop_count=list(struct.unpack('<8I',bytes(t.read_memory_block8(sy['CompMinStopCount']+8,32)))),
                    run_count=list(struct.unpack('<8I',bytes(t.read_memory_block8(sy['CompMinRunCount']+8,32)))),
                    output=list(t.read_memory_block8(sy['output'],16)),AO=read_params(t,sy,914,10),EEV_target=read_params(t,sy,1145,8),EEV_current=read_params(t,sy,1153,8),
                    sequence_diag=read_params(t,sy,885,3),PID=read_params(t,sy,872,10),ambient_mirror=read_params(t,sy,1290,4),faults=read_params(t,sy,594,54),
                    room_target=read_params(t,sy,738,2),units=[])
                r.update(preopen_ready=list(t.read_memory_block8(sy['EEVPreopenReadyFlag'],8)),preopen_timing=list(t.read_memory_block8(sy['EEVPreopenTiming'],8)),
                    preopen_tick=list(struct.unpack('<8Q',bytes(t.read_memory_block8(sy['EEVPreopenTick'],64)))),prepare_mask=list(t.read_memory_block8(sy['CompPrepareMask'],5)),
                    comp_action_tick=u64('CompLastActionTick'),bus_unit=t.read8(sy['PSC316BusUnit']),bus_address=t.read16(sy['PSC316BusAddress']),bus_tick=u64('PSC316BusTick'))
                for u in (1,4):
                    rs,ro=fw.structs['UNIT_STATUS_STRU_Read'];ws,wo=fw.structs['UNIT_STATUS_STRU_Write']
                    get=lambda b,o:list(struct.unpack('<2h',bytes(t.read_memory_block8(b+o,4))))
                    r['units'].append(dict(station=u,status=get(sy['UnitReadStatus']+u*rs,ro['CompStatus']),request=get(sy['UnitWriteStatus']+u*ws,wo['CompControl']),frequency=get(sy['UnitWriteStatus']+u*ws,wo['CompVVFfre'])))
            else:
                pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
                tick=r['tick'];permit=list(struct.unpack('<5Q',bytes(t.read_memory_block8(sy['AmbientPermitTick'],40))))
                r.update(station=read_params(t,sy,197,1)[0],GPIO=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)],
                    output=list(t.read_memory_block8(sy['output'],8)),AO=list(struct.unpack('<2H',bytes(t.read_memory_block8(sy['DA'],4)))),
                    requests=read_params(t,sy,1400,14),status=read_params(t,sy,1420,82),faults=read_params(t,sy,600,28),EEV=read_params(t,sy,805,8),
                    ambient_lock=t.read8(sy['AmbientLockout']),ambient_wait=t.read8(sy['AmbientWaitActive']),ambient_elapsed=[round((tick-v)/1000,3) for v in permit],
                    ambient_timing=list(t.read_memory_block8(sy['AmbientPermitTiming'],5)),
                    no_comp_seconds=t.read32(sy['OutdoorFanNoCompSeconds']),second_pulse=t.read8(sy['uc1s']))
            z['boards'].append(r)
        stream.write(json.dumps(z,ensure_ascii=False,separators=(',',':'))+'\n')
        a=z['boards'][0];sig=(a['request'],a['state'],a['comm'],a['sequence_diag'],[(r['GPIO'],r['ambient_lock']) for r in z['boards'][1:]])
        if sig!=last:q['events'].append(z);save();last=sig
        if z['t']-notice>25:
            print('TRACE',label,z['at'],'step',a['state'][9],'PID',a['PID'][-2:],'timers',a['run_count'],'DO',[(r['station'],r['GPIO'],r['AO'],r['ambient_lock']) for r in z['boards'][1:]],flush=True);notice=z['t']
        assert a['gate']==0 and a['mode']==0,('normal cooling changed by operator',z)
        assert sorted(r['station'] for r in z['boards'][1:])==[1,4],('station changed during capture',z)
        return z
    def wait(label,pred,timeout):
        end=time.monotonic()+timeout;since=None
        while True:
            z=sample(label)
            if pred(z):
                if since is None:since=z['t']
                if z['t']-since>=.3:q['checks'].append(dict(name=label,passed=True,observed=z));save();print('PASS',label,flush=True);return z
            else:since=None
            assert time.monotonic()<end,('timeout',label,z);time.sleep(.06)
    def stopped(z):return z['boards'][0]['request']==0 and z['boards'][0]['state'][9]==0 and all(not any(r['GPIO']) and not any(r['AO']) for r in z['boards'][1:])
    try:
        q['source_before']=inventory();q['config_before']=config(c);save()
        for name,uid,target,_ in BOARDS:
            ss=stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}))
            image=OUT/('PRODUCTION/PSC330_V10.82_PRODUCTION.hex' if name=='330' else 'PRODUCTION/PSC316_V12.58_PRODUCTION.hex');d.verify(ss.target,image)
            fw=Firmware(image.with_suffix('.axf'));boards.append((ss.target,{n:v[0] for n,v in fw.symbols.items()},name,fw))
        q['artifacts']={n:d.sha(OUT/'PRODUCTION'/n) for n in ('PSC330_V10.82_PRODUCTION.hex','PSC316_V12.58_PRODUCTION.hex')};save()
        q['outdoor_config_before']={name:read_params(t,sy,165,42) for t,sy,name,fw in boards[1:]}
        q['baseline']=sample('current startup baseline');save()
        assert stopped(q['baseline']) and q['baseline']['boards'][0]['mode']==0
        assert q['baseline']['boards'][0]['comm'][0]==0 and q['baseline']['boards'][0]['comm'][3]==0
        assert q['baseline']['boards'][0]['faults'][23]==0, 'AI3 input must be healthy before fresh timing run'
        assert all(not any(r['faults']) for r in q['baseline']['boards'][1:]), 'restore all316 analog inputs first'
        q['start_written']=dict(at=d.now(),t=time.monotonic(),address=398,value=1)
        q['writes'].append(q['start_written']);save();c.write_single_register(1,398,1)
        q['all_on']=wait('current startup fourcompressorGPIOon',lambda z:all(r['GPIO'][:2]==[1,1] for r in z['boards'][1:]),timeout=520)
        end=time.monotonic()+25
        while time.monotonic()<end:
            z=sample('loaded before normalstop');assert all(r['GPIO'][:2]==[1,1] for r in z['boards'][1:]),('unexpected compressor drop',z);time.sleep(.06)
        wrstop();q['all_stopped']=wait('normal unloading alloutputs and indoor stopped',stopped,timeout=520)
        q['final_eev_zero']=wait('final step0 all indoorEEV zero',lambda z:stopped(z) and not any(z['boards'][0]['EEV_current']),timeout=60)
        end=time.monotonic()+10
        while time.monotonic()<end:
            z=sample('final stopped stable');assert stopped(z);time.sleep(.06)
        q['sequence_completed']=True
    except BaseException:q['error']=traceback.format_exc();save();raise
    finally:
        try:
            if boards:
                if not stop_sent:wrstop()
                q['cleanup']=wait('final normalstop confirmed',stopped,timeout=520)
                q['config_after']=config(c);ignore={1,107,115,118,119,166,167,259,373}
                q['config_changes']={a:[v,q['config_after'][a]] for a,v in q['config_before'].items() if v!=q['config_after'][a] and int(a) not in ignore}
                assert not q['config_changes'],q['config_changes']
                q['outdoor_config_after']={name:read_params(t,sy,165,42) for t,sy,name,fw in boards[1:]}
                assert q['outdoor_config_after']==q['outdoor_config_before']
                assert inventory()==q['source_before'];q['restored']=True
        except BaseException:q['cleanup_error']=traceback.format_exc();save();raise
        finally:stack.close();c.close();stream.close();q.update(finished=d.now(),passed=bool(q.get('sequence_completed') and q.get('restored')));save()
    print('FULL START AND NORMALSTOP CAPTURE COMPLETE',flush=True)

if __name__=='__main__':main()
