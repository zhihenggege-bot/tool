"""Real count4, no21 board: configured protection and normal startup acceptance."""
import json
import time
import traceback
from contextlib import ExitStack
import deploy_production_v1064_v1246_20261118 as d
from build_valveboard_gate_v1081_20261126 import OUT,DAY,inventory
from diagnose_manual_do_20261126 import BOARDS,read_params

def main():
    folder=DAY/'板测';folder.mkdir();path=folder/'结果.json';stream=(folder/'原始同步采样.jsonl').open('x',encoding='utf8',buffering=1)
    q=dict(passed=False,started=d.now(),checks=[],writes=[],events=[],scope='normal HMI330 settings/start/stop; DIP3/4 unchanged, no fault/output/timer forcing; no physical21, isolated loads authorized')
    c=d.client();stack=ExitStack();attached=[];last=None;notice=0;expected_count=4
    def save():path.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    def wr(a,v):q['writes'].append(dict(at=d.now(),t=time.monotonic(),address=a,value=v));save();c.write_single_register(1,a,v)
    def sample(label):
        nonlocal last,notice
        z=dict(at=d.now(),t=time.monotonic(),label=label,boards=[])
        for t,sy,name in attached:
            r=dict(board=name,tick=int.from_bytes(bytes(t.read_memory_block8(sy['Systick_1ms'],8)),'little'),gate=read_params(t,sy,1300,1)[0])
            if name=='330':
                r.update(count=read_params(t,sy,388,1)[0],reheat=read_params(t,sy,304,1)[0],mode=read_params(t,sy,236,1)[0],request=read_params(t,sy,398,1)[0],
                    status=read_params(t,sy,700,11),faults=read_params(t,sy,594,54),fan_outputs=read_params(t,sy,914,16),output=list(t.read_memory_block8(sy['output'],20)),
                    commands=read_params(t,sy,1400,12),diag=read_params(t,sy,1350,22),valve_count=t.read32(sy['Valvecount']),
                    module=t.read8(sy['ModuleNum']),bus_unit=t.read8(sy['PSC316BusUnit']),bus_active=t.read8(sy['PSC316BusActive']),bus_addr=t.read16(sy['PSC316BusAddress']),IOvalid=read_params(t,sy,2908,4))
                assert r['gate']==0 and r['count']==expected_count,r
            else:
                pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
                r.update(station=read_params(t,sy,197,1)[0],faults=read_params(t,sy,600,28),commands=read_params(t,sy,1400,12),GPIO=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)])
            z['boards'].append(r)
        stream.write(json.dumps(z,ensure_ascii=False,separators=(',',':'))+'\n')
        a=z['boards'][0];sig=(a['request'],a['status'],a['faults'],a['fan_outputs'],a['output'],[r.get('GPIO') for r in z['boards'][1:]])
        if sig!=last:q['events'].append(z);save();last=sig
        if z['t']-notice>25:print('TRACE',label,'status',a['status'][0],a['status'][9:],'610',a['faults'][16],'req',a['request'],'valvecount',a['valve_count'],'fans',a['fan_outputs'],flush=True);notice=z['t']
        return z
    def wait(label,fn,timeout=45,stable=.4):
        end=time.monotonic()+timeout;since=None
        while True:
            z=sample(label)
            if fn(z):
                if since is None:since=z['t']
                if z['t']-since>=stable:q['checks'].append(dict(name=label,passed=True,observed=z));save();print('PASS',label,flush=True);return z
            else:since=None
            assert time.monotonic()<end,('timeout',label,z);time.sleep(.1)
    def stopped(z):return z['boards'][0]['request']==0 and z['boards'][0]['status'][9]==0 and not any(z['boards'][0]['fan_outputs']) and all(not any(r['GPIO'][:2]) for r in z['boards'][1:])
    try:
        q['source_before']=inventory();q['settings_before']={str(a):c.read_holding_registers(1,a,n) for a,n in ((30,1),(163,4),(236,1),(304,1),(315,30),(388,1),(1298,1),(1319,26),(1926,42),(1974,42))};save()
        assert q['settings_before']['304']==[0] and q['settings_before']['163'][0]==0 and c.read_holding_registers(1,398,1)==[0]
        for name,uid,target,_ in BOARDS:
            ss=stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}))
            image=OUT/('PRODUCTION/PSC330_V10.81_PRODUCTION.hex' if name=='330' else 'PRODUCTION/PSC316_V12.58_PRODUCTION.hex');d.verify(ss.target,image);attached.append((ss.target,d.symbols(image.with_suffix('.axf')),name))
        q['outdoor_settings_before']={name:read_params(t,sy,165,33) for t,sy,name in attached[1:]};q['baseline']=sample('newfirmware baseline');save()
        wait('reheatdisabled count4 no610 noSysFault',lambda z:z['boards'][0]['faults'][16]==0 and z['boards'][0]['status'][10]==0)
        # No wired21: enable the real feature and leave all processoutputs stopped.
        # Existing display task disables condenser reheat for3+ outdoorunits.
        # Test its supported configuration without changing DIP3/4.
        expected_count=2;wr(388,2);wr(304,1)
        wait('supported2unit configuration retains304=1',lambda z:z['boards'][0]['reheat']==1)
        wait('configured reheat absent21 retains610 protection',lambda z:z['boards'][0]['faults'][16]==1 and z['boards'][0]['status'][10]==1 and z['boards'][0]['status'][0]==2,timeout=180)
        wr(398,1)
        wait('enabled missing21 rejects normalstart, requestclears',lambda z:z['boards'][0]['request']==0 and z['boards'][0]['status'][0]==2 and z['boards'][0]['status'][9]==0)
        wr(304,0);expected_count=4;wr(388,4)
        wait('disableunusedextension releases610 and globalfault',lambda z:z['boards'][0]['faults'][16]==0 and z['boards'][0]['status'][10]==0,timeout=45)
        # Unchanged actual configured heating start; no shorter timer settings.
        wr(398,1)
        wait('normalstart accepted request retained step1',lambda z:z['boards'][0]['request']==1 and z['boards'][0]['status'][9]>=1 and z['boards'][0]['status'][10]==0,timeout=100)
        q['normal_run']=wait('normalconfigured start reaches step2 fansON',lambda z:z['boards'][0]['request']==1 and z['boards'][0]['status'][9]==2 and z['boards'][0]['status'][10]==0 and any(z['boards'][0]['fan_outputs']),timeout=260)
        end=time.monotonic()+35;bus21=0;runtime=[]
        while time.monotonic()<end:
            z=sample('normalrun sustained no21 missingboardfault');a=z['boards'][0]
            assert a['request']==1 and a['status'][9]==2 and a['status'][10]==0 and a['faults'][16]==0,('normalrun unexpectedly stopped',z)
            if a['bus_active'] and a['bus_unit']==21:bus21+=1
            runtime.append(z);time.sleep(.1)
        assert bus21==0;q['normal_sustain']=dict(samples=len(runtime),observed21_transactions=bus21,seconds=35);save()
        wr(398,0);q['normal_stop']=wait('normalstop completes allfans and compressors off',stopped,timeout=240)
        q['sequence_completed']=True
    except BaseException:q['error']=traceback.format_exc();save();raise
    finally:
        try:
            wr(398,0)
            if q.get('settings_before'):
                wr(304,q['settings_before']['304'][0]);expected_count=q['settings_before']['388'][0];wr(388,expected_count)
            if attached:q['cleanup']=wait('cleanup normalstop complete',stopped,timeout=240)
            q['settings_after']={str(a):c.read_holding_registers(1,a,n) for a,n in ((30,1),(163,4),(236,1),(304,1),(315,30),(388,1),(1298,1),(1319,26),(1926,42),(1974,42))}
            # Saved loader163+3 and runtime-dependent module mirrors may lag;
            # compare persistent local settings and direct outdoor configuration.
            for a in ('30','236','304','315','388','1298','1319'):assert q['settings_after'][a]==q['settings_before'][a],('settings changed',a)
            assert q['settings_after']['163'][:3]==q['settings_before']['163'][:3]
            q['outdoor_settings_after']={name:read_params(t,sy,165,33) for t,sy,name in attached[1:]};assert q['outdoor_settings_after']==q['outdoor_settings_before']
            assert inventory()==q['source_before'];q['restored']=True
        except BaseException:q['cleanup_error']=traceback.format_exc();save();raise
        finally:stack.close();c.close();stream.close();q.update(finished=d.now(),passed=bool(q.get('sequence_completed') and q.get('restored')));save()
    print('V10.81 BOARD FEATUREGATE AND NORMALSTART PASS',len(q['checks']),flush=True)

if __name__=='__main__':main()
