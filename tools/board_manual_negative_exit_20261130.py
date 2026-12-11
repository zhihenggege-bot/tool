"""V10.83 real COM6 manual commands. Probe writes only raw sensor stimulus.

Record GPIO/AO/EEV, retain formal compressor/recovery timing and real arbitration.
"""
import json
import multiprocessing as mp
import queue
import time
import traceback
import board_defrost_supplement_20261127 as base
from build_manual_defrost_v1083_20261127 import OUT
from pathlib import Path
DAY=Path(__file__).resolve().parents[1]/"测试证据/手动化霜负环温自然退出_20261130"
from test_defrost_lifecycle_arm import Firmware
from diagnose_manual_do_20261126 import BOARDS, read_params
import deploy_production_v1064_v1246_20261118 as d

base.OUT=OUT;base.DAY=DAY

class Bench(base.Bench):
    def setup(self):
        self.log['scope']='330V10.83/316V12.58 real stations1/2; COM6 FC06/16 commands, raw NTC simulation only'
        self.log['unresolved_spec_boundaries']=['Separate defrost global-1s-phase early-end issue unchanged']
        self.c=d.client();self.log['source_before']=base.inventory()
        self.log['parameters_before']={str(a+i):v for a,n in ((0,125),(125,125),(250,125),(375,125),(1319,81),(1830,125),(1955,67))
            for i,v in enumerate(self.c.read_holding_registers(1,a,n))}
        assert self.rd(398)==self.rd(709)==self.rd(1300)==0 and self.rd(388)==2
        self.ss=d.ConnectHelper.session_with_chosen_probe(unique_id=BOARDS[0][1],target_override=BOARDS[0][2],
            options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000});self.ss.open()
        image=OUT/'PRODUCTION/PSC330_V10.83_PRODUCTION.hex'
        self.log['330_flash_verified']=d.verify(self.ss.target,image);fw=Firmware(image.with_suffix('.axf'))
        self.sy={n:v[0] for n,v in fw.symbols.items()};self.fw=fw
        ctx=mp.get_context('spawn')
        for board in BOARDS[1:]:
            image=OUT/'PRODUCTION/PSC316_V12.58_PRODUCTION.hex';fw=Firmware(image.with_suffix('.axf'))
            with d.ConnectHelper.session_with_chosen_probe(unique_id=board[1],target_override=board[2],
                options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}) as ss:d.verify(ss.target,image)
            values=ctx.Array('i',[-1]*8);stop=ctx.Event();messages=ctx.Queue()
            proc=ctx.Process(target=base.worker,args=(board,fw.symbols,values,stop,messages,str(DAY/(board[0]+'_原始采样.jsonl'))))
            proc.start();kind,ready=messages.get(timeout=25);assert kind=='ready',(kind,ready)
            u=ready['station'];assert u in (1,2) and u not in self.workers
            self.workers[u]=dict(proc=proc,stop=stop,messages=messages,values=values,ready=ready,board=board,fw=fw)
        self.log['baseline']=self.sample('baseline');self.save()
        assert all(not any(v['faults']) and not any(v['gpio']) for v in self.last.values())
        self.temp(1,{0:80,1:100,2:100});self.temp(2,{0:80,1:100,2:100})
        for a,v in {125:0,126:0,127:0,128:1,129:1,248:0,332:1,333:0,334:0,
            329:2,330:0,336:1,327:0,161:300,412:1,426:100,427:1,428:0,
            1392:5,1393:65516,1394:100,1395:15,1396:16,1397:400,1398:4,1399:4,236:1}.items():self.wr(a,v)
        self.wait('heat settings propagated',lambda z:all(v['settings'][20:28]==[5,-20,100,15,16,400,4,4] for v in self.last.values()),60)
        # Screen-selected unit is deliberately neither target1 nor target4.
        self.wr(540,1)

    def sample(self,label):
        for u,w in self.workers.items():
            while True:
                try:kind,z=w['messages'].get_nowait()
                except queue.Empty:break
                if kind=='error':raise RuntimeError(z)
                if kind=='sample':self.last[u]=z
            if u not in self.last:
                kind,z=w['messages'].get(timeout=10);assert kind=='sample',(kind,z);self.last[u]=z
            assert w['proc'].is_alive() and time.monotonic()-self.last[u]['t']<3,('stale acquisition',u)
        t=self.ss.target;sy=self.sy
        z=dict(at=d.now(),t=time.monotonic(),label=label,state=read_params(t,sy,700,11),
            request=read_params(t,sy,398,1)[0],mode=read_params(t,sy,236,1)[0],gate=read_params(t,sy,1300,1)[0],
            owner=t.read8(sy['PSC316DefrostOwner']),comm=read_params(t,sy,594,4),faults=read_params(t,sy,594,54),
            EEV_target=read_params(t,sy,1145,8),EEV_current=read_params(t,sy,1153,8),
            PID=read_params(t,sy,872,10),output=list(t.read_memory_block8(sy['output'],16)),AO=read_params(t,sy,914,10),
            unit_mirrors={str(u):read_params(t,sy,1550+70*(u-1),7) for u in (1,2)},
            outdoor={str(u):dict(t=v['t'],tick=v['tick'],gpio=v['gpio'],published=v['published'][:2]) for u,v in self.last.items()})
        assert z['gate']==0,'factory IO gate unexpectedly enabled'
        assert all(v['settings'][32]==u for u,v in self.last.items()),'station changed'
        assert sum(v['symbols']['PSC316DefrostState'][0] in (1,2) for v in self.last.values())<=1,('simultaneous defrost/recovery',z)
        self.stream.write(json.dumps(z,separators=(',',':'))+'\n')
        if z['t']-self.notice>25:
            print('DEFROST',label,z['at'],'owner',z['owner'],'step',z['state'][9],
                [(u,v['gpio'],v['published'][:3],v['symbols']['DefGapCount'][:2]) for u,v in self.last.items()],flush=True)
            self.notice=z['t'];self.log['progress']=dict(label=label,at=z['at']);self.save()
        return z

    def command(self,a,v,fn=6,expected=True):
        e=dict(at=d.now(),t=time.monotonic(),address=a,value=v,fn=fn,expected_ack=expected,method='real COM6 Modbus')
        self.log.setdefault('manual_commands',[]).append(e);self.save()
        try:
            if fn==6:self.c.write_single_register(1,a,v)
            else:self.c.write_multiple_registers(1,a,[v])
            e['acknowledged']=True
        except Exception as ex:e['acknowledged']=False;e['error']=str(ex)
        e['finished']=d.now();self.save();assert e['acknowledged']==expected,e
        if expected:self.wait('command word consumed '+str(a),lambda z:self.rd(a)==0,5)
        return e

    def manual(self,u,comp,enter,fn=6):
        self.wait('330 confirmed '+str(u)+'/'+str(comp)+' '+('heat' if enter else 'defrost'),
            lambda z:z['unit_mirrors'][str(u)][4+comp]==(3 if enter else 4),20)
        assert self.rd(540)==1 and self.rd(1300)==0
        a=1323+2*(u-1)+(comp-1);return self.command(a,1 if enter else 2,fn)

    def load(self,label='four compressors loaded'):
        self.wait(label,lambda z:all(self.both(u) and self.state(u)==0 for u in (1,2)),550)

    def run(self):
        self.setup()
        self.wr(1398,2);self.wr(1399,3)
        self.wait('positive2min negative3min settings reached316',lambda z:
            all(v['settings'][26:28]==[2,3] for v in self.last.values()),50)
        self.wr(398,1);self.load('negative ambient test heating loaded')
        self.temp(2,{0:-10})
        self.wait('unit2 real published ambient minus1C',lambda z:
            self.last[2]['published'][2]==-10 and self.both(2) and self.state(2)==0,20)
        self.hold('negative ambient stable before manual entry',5,lambda z:
            self.last[2]['published'][2]==-10 and self.both(2))
        self.manual(2,2,True,6)
        self.wait('LIVE unit2 negative ambient manual defrost',lambda z:
            self.state(2)==1 and self.both(2) and z['unit_mirrors']['2'][5:7]==[4,4],35)
        self.mark('NEGATIVE180S entry confirmed NO manual exit')
        print('LIVE_NEGATIVE_DEFROST UNIT2 1625=4 1626=4 MAX180S',flush=True)
        self.wait('unit2 natural180s timeout recovery',lambda z:self.state(2)==2,205)
        assert not any(self.last[2]['gpio'][:2])
        self.mark('NEGATIVE180S natural exit both compressors off')
        self.recover(2,'negative180s')
        assert len(self.log['manual_commands'])==1 and self.log['manual_commands'][0]['value']==1
        self.log['cases'].append(dict(unit=2,circuit=2,ambient10=-10,positive_minutes=2,negative_minutes=3,manual_exit=False))
        self.log['sequence_completed']=True;self.save()

    def finish(self):
        try:
            if self.c and self.ss and self.workers:
                self.wr(398,0)
                for u in self.workers:self.temp(u,{0:80,1:100,2:100,5:None})
                self.wait('cleanup normalstop all outputs off',lambda z:z['state'][9]==0
                    and all(not any(v['gpio']) and not any(v['AO']) for v in self.last.values()),650)
                for a,v in reversed(list(self.changed.items())):
                    if a==398:continue
                    e=dict(at=d.now(),address=a,value=v,restore=True);self.log['writes'].append(e)
                    self.c.write_single_register(1,a,v);e['readback']=self.rd(a);assert e['readback']==v,e
                for w in self.workers.values():
                    with w['values'].get_lock():w['values'][:]=[-1]*8
                self.hold('real inputs restored stopped',12)
                self.log['restoration_differences']={str(a):[v,self.rd(a)] for a,v in self.changed.items() if a!=398 and self.rd(a)!=v}
                assert not self.log['restoration_differences']
                assert base.inventory()==self.log['source_before'];self.log['restored']=True
        except BaseException:self.log['cleanup_error']=traceback.format_exc();self.save();raise
        finally:
            for w in self.workers.values():w['stop'].set()
            for w in self.workers.values():
                w['proc'].join(10)
                if w['proc'].is_alive():w['proc'].terminate();w['proc'].join(3)
            if self.ss:self.ss.close()
            if self.c:self.c.close()
            self.stream.close();self.log['finished']=d.now();self.save()

def main():
    b=Bench()
    try:b.run()
    except BaseException:b.log['error']=traceback.format_exc();b.save();raise
    finally:b.finish()
    print('V10.83 COM6 MANUAL DEFROST SEQUENCE COMPLETE',flush=True)

if __name__=='__main__':main()
