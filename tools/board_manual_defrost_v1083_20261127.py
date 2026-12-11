"""V10.83 real COM6 manual commands. Probe writes only raw sensor stimulus.

Record GPIO/AO/EEV, retain formal compressor/recovery timing and real arbitration.
"""
import json
import multiprocessing as mp
import time
import traceback
import board_defrost_supplement_20261127 as base
from build_manual_defrost_v1083_20261127 import OUT, DAY
from test_defrost_lifecycle_arm import Firmware
from diagnose_manual_do_20261126 import BOARDS, read_params
import deploy_production_v1064_v1246_20261118 as d

base.OUT=OUT;base.DAY=DAY

class Bench(base.Bench):
    def setup(self):
        self.log['scope']='330V10.83/316V12.58 real stations1/4; COM6 FC06/16 commands, raw NTC simulation only'
        self.log['unresolved_spec_boundaries']=['Separate defrost global-1s-phase early-end issue unchanged']
        self.c=d.client();self.log['source_before']=base.inventory()
        self.log['parameters_before']={str(a+i):v for a,n in ((0,125),(125,125),(250,125),(375,125),(1319,81),(1830,125),(1955,67))
            for i,v in enumerate(self.c.read_holding_registers(1,a,n))}
        assert self.rd(398)==self.rd(709)==self.rd(1300)==0 and self.rd(388)==4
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
            u=ready['station'];assert u in (1,4) and u not in self.workers
            self.workers[u]=dict(proc=proc,stop=stop,messages=messages,values=values,ready=ready,board=board,fw=fw)
        self.log['baseline']=self.sample('baseline');self.save()
        assert all(not any(v['faults']) and not any(v['gpio']) for v in self.last.values())
        self.temp(1,{0:80,1:100,2:100});self.temp(4,{0:80,1:100,2:100})
        for a,v in {125:0,126:0,127:0,128:1,129:1,248:0,332:1,333:0,334:0,
            329:2,330:0,336:1,327:0,161:300,412:1,426:100,427:1,428:0,
            1392:5,1393:65516,1394:100,1395:15,1396:16,1397:400,1398:4,1399:4,236:1}.items():self.wr(a,v)
        self.wait('heat settings propagated',lambda z:all(v['settings'][20:28]==[5,-20,100,15,16,400,4,4] for v in self.last.values()),60)
        # Screen-selected unit is deliberately neither target1 nor target4.
        self.wr(540,2)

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
        assert self.rd(540)==2 and self.rd(1300)==0
        a=1323+2*(u-1)+(comp-1);return self.command(a,1 if enter else 2,fn)

    def run(self):
        self.setup()
        for fn in (6,16):
            for a in range(1323,1331):self.command(a,0,fn)
        # All nonzero requests must be rejected while the plant is stopped.
        for a in range(1323,1331):self.command(a,1,expected=False)
        self.wr(398,1);self.load('normal heating four compressors loaded')
        for u,c,fn in ((1,1,6),(4,1,16),(1,2,16),(4,2,6)):
            label=f'unit{u} circuit{c} FC{fn}'
            self.mark(label+' pre-command')
            self.manual(u,c,True,fn)
            self.wait(label+' active group',lambda z:self.state(u)==1 and self.both(u) and z['owner']==u,35)
            self.hold(label+' actual defrost DO stable',6,lambda z:self.state(u)==1 and self.both(u)
                and not any(self.last[u]['gpio'][2:6]) and self.last[u]['gpio'][7]==0)
            if u==1 and c==1:
                # Missing units retain their ordinary communication inhibition.
                for a in (1325,1326,1327,1328):self.command(a,1,expected=False)
                self.command(1323,3,expected=False)
            self.manual(u,c,False,16 if fn==6 else 6)
            self.wait(label+' both compressors OFF',lambda z:not any(self.last[u]['gpio'][:2]),25)
            self.recover(u,label)
            self.log['cases'].append(dict(unit=u,circuit=c,enter_fn=fn,exit_fn=16 if fn==6 else 6,passed=True))
            self.save()
            if (u,c)!=(4,2):self.load(label+' normal heat restored')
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
