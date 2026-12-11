"""Current production board safety tests with isolated relay loads.

Only raw ADC/NTC acquisition stimulus, normal330HMI settings and commands.
S06 additionally masks UART5 receiver at peripheral CR1, then restores it.
Never writes fault bits, lifecycle states, output requests, timer counters or GPIO.
No firmware flash. User confirmed power loads disconnected2026-12-01.
"""
import argparse,json,math,struct,threading,time,traceback,multiprocessing as mp,queue
from pathlib import Path
import deploy_production_v1064_v1246_20261118 as d
from diagnose_manual_do_20261126 import BOARDS
from test_defrost_lifecycle_arm import Firmware

ROOT=Path(__file__).resolve().parents[1];DAY=ROOT/'测试证据/安全问题在线验证_20261201'
IMAGES=ROOT/'.codex-tmp/defrost_clock_v1259_20261130/PRODUCTION'
IMAGE_NAMES={'330':'PSC330_V10.83_PRODUCTION','316':'PSC316_V12.59_PRODUCTION'}

def signed(v):return v-65536 if v>=32768 else v

class Board:
    def __init__(self,info,path):
        self.info=info;self.name,self.uid,target,_=info;self.indoor=self.name=='330'
        self.image=IMAGES/(IMAGE_NAMES['330' if self.indoor else '316']+'.hex')
        self.ss=d.ConnectHelper.session_with_chosen_probe(unique_id=self.uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':500000})
        self.ss.open();self.t=self.ss.target;self.fw=Firmware(self.image.with_suffix('.axf'));self.sy=self.fw.symbols
        self.verified=d.verify(self.t,self.image);self.lock=threading.RLock();self.stop=threading.Event();self.raw_ntc={};self.adc=None;self.rx_off=False
        self.pbase=self.sy['Parameter'][0];self.u=0 if self.indoor else self.p(197)
        self.table=struct.unpack('<201f',bytes(self.t.read_memory_block8(self.sy['NTCtable'][0],804)))
        self.cal=[self.p((495 if self.indoor else 493)-i) for i in range(12 if self.indoor else 8)]
        self.error=None;self.last=None;self.rx_original=None;self.stream=path.open('x',encoding='utf8',buffering=1)
        self.thread=threading.Thread(target=self.worker,daemon=True);self.thread.start()
    def p(self,a,n=1):
        with self.lock if hasattr(self,'lock') else threading.RLock():
            if hasattr(self,'raw_ntc'):self.stimulate()
            v=list(struct.unpack('<'+'h'*n,bytes(self.t.read_memory_block8(self.sy['Parameter'][0]+2*a,2*n))))
        return v[0] if n==1 else v
    def temp(self,values):
        with self.lock:
            for ch,temp in values.items():
                if temp is None:self.raw_ntc.pop(ch,None);continue
                if temp=='fault':self.raw_ntc[ch]=0;continue
                value=(temp-self.cal[ch])/10;i=math.floor(value)+50;fract=value-(i-50)
                assert 0<=i<200
                r=self.table[i]+fract*(self.table[i+1]-self.table[i]);self.raw_ntc[ch]=round(2.048*r/(5.1+r)/.0000625)
    def var(self,name):
        self.stimulate();a,n=self.sy[name];return bytes(self.t.read_memory_block8(a,n))
    def stimulate(self):
        now=time.monotonic()
        if now-getattr(self,'last_stimulus',0)<.004:return
        full=now-getattr(self,'last_full_stimulus',0)>.025
        keys=sorted(self.raw_ntc)
        if keys and keys==list(range(len(keys))):
            values=[self.raw_ntc[i] for i in keys];packed=list(struct.pack('<'+'H'*len(values),*values))
            if full:
                self.t.write_memory_block8(self.sy['ADbuffer'][0],packed)
                self.t.write_memory_block8(self.sy['NTC_Val_Filter'][0],list(struct.pack('<'+'H'*(20*len(values)),*(v for v in values for _ in range(20)))))
            self.t.write_memory_block8(self.sy['NTC_AD'][0],packed)
        else:
            for ch,v in self.raw_ntc.items():
                if full:
                    self.t.write16(self.sy['ADbuffer'][0]+2*ch,v)
                    self.t.write_memory_block8(self.sy['NTC_Val_Filter'][0]+40*ch,list(struct.pack('<20H',*([v]*20))))
                self.t.write16(self.sy['NTC_AD'][0]+2*ch,v)
        if self.adc is not None:
            n=self.sy['ADC_Val'][1]//2
            self.t.write_memory_block8(self.sy['ADC_Val'][0],list(struct.pack('<'+'H'*n,*([self.adc]*n))))
            if full:
                n=self.sy['ADC_Val_Filter'][1]//2
                self.t.write_memory_block8(self.sy['ADC_Val_Filter'][0],list(struct.pack('<'+'H'*n,*([self.adc]*n))))
        self.t.flush();self.last_stimulus=time.monotonic()
        if full:self.last_full_stimulus=self.last_stimulus
    def snapshot(self,gap):
        if self.indoor:
            blocks=((0,125),(125,125),(250,125),(375,125),(500,94),(594,54),(700,171),(872,70),(1145,16),(1229,60),(1290,10),(1300,19),(1319,81),(1830,96),(2680,98))
        else:blocks=((0,125),(125,125),(302,48),(500,94),(600,28),(700,30),(800,15),(1298,2),(1400,14),(1420,158))
        ps={str(a+i):v for a,n in blocks for i,v in enumerate(self.p(a,n))}
        z=dict(at=d.now(),t=time.monotonic(),unit=self.u,parameters=ps,input_gap_s=gap,
               requested_ntc=dict(self.raw_ntc),requested_adc=self.adc,uart_rx_mask_requested=self.rx_off,
               AI=list(struct.unpack('<'+'h'*(self.sy['AI'][1]//2),self.var('AI'))),
               sensor_status=list(self.var('SensorStatus')),output=list(self.var('output')),
               DA=list(struct.unpack('<'+'H'*(self.sy['DA'][1]//2),self.var('DA'))),symbols={})
        names=('Systick_1ms','PSC316DefrostOwner','UnitCommErr','PSC316UnitLastRespTick','PSC316DefrostState',
               'PSC316DefrostRunMs','PSC316DefrostEligible','PSC316DefrostStarted','PSC316DefrostEnded',
               'CompRunTime','CompStopTime','EnableCheckLow','AmbientLockout','AmbientWaitActive',
               'IndoorSensorPartialStopFlag','EEVSpecStage','EEVSpecHoldCount','PSC316DefrostRecoveryTick',
               'PSC316DefrostOffTick','PSC316DefrostOffTiming')
        for name in names:
            if name in self.sy:
                raw=self.var(name);z['symbols'][name]=dict(size=len(raw),bytes=list(raw))
        if not self.indoor:
            pb=self.t.read16(0x40010c0c);pd=self.t.read16(0x4001140c)
            z['gpio']=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)]
            z['uart5_cr1']=self.t.read16(0x4000500c)
        return z
    def worker(self):
        try:
            last=time.monotonic();lastfull=0;nextsample=0;maxgap=0
            while not self.stop.is_set():
                with self.lock:
                    now=time.monotonic();full=now-lastfull>.025
                    self.stimulate()
                    if not self.indoor:
                        if self.rx_off and self.rx_original is None:
                            self.rx_original=self.t.read16(0x4000500c);self.t.write16(0x4000500c,self.rx_original&~4)
                        elif not self.rx_off and self.rx_original is not None:
                            self.t.write16(0x4000500c,self.rx_original);self.rx_original=None
                    self.t.flush();now=time.monotonic();maxgap=max(maxgap,now-last);last=now
                    if full:lastfull=now
                    if now>=nextsample:
                        self.last=self.snapshot(maxgap);self.stream.write(json.dumps(self.last,separators=(',',':'))+'\n')
                        nextsample=now+(.4 if self.indoor else .2);maxgap=0
                self.stop.wait(.004)
        except BaseException:self.error=traceback.format_exc()
        finally:
            if self.rx_original is not None:
                try:self.t.write16(0x4000500c,self.rx_original);self.t.flush()
                except BaseException:self.error=(self.error or '')+'\nRX restore failed\n'+traceback.format_exc()
    def close(self):
        with self.lock:self.raw_ntc.clear();self.adc=None;self.rx_off=False
        time.sleep(.1);self.stop.set();self.thread.join(15);self.ss.close();self.stream.close()

def process_board(info,path,controls,stop,messages):
    b=None;messages.cancel_join_thread()
    try:
        b=Board(info,Path(path))
        messages.put(('ready',dict(u=b.u,table=b.table,cal=b.cal,verified=b.verified)))
        last=0
        while not stop.is_set():
            with controls.get_lock():v=list(controls[:])
            with b.lock:
                b.raw_ntc={i:raw for i,raw in enumerate(v[:12]) if raw>=0}
                b.adc=None if v[12]<0 else v[12];b.rx_off=bool(v[13])
            if b.error:raise RuntimeError(b.error)
            if b.last and b.last['t']!=last:
                messages.put(('sample',b.last));last=b.last['t']
            stop.wait(.005)
    except BaseException:messages.put(('error',traceback.format_exc()))
    finally:
        if b:
            try:b.close()
            except BaseException:messages.put(('error',traceback.format_exc()))

class RemoteBoard:
    """Own each USB probe in a separate process, as established board runners do."""
    def __init__(self,info,path):
        ctx=mp.get_context('spawn');self.controls=ctx.Array('i',[-1]*13+[0]);self.stop=ctx.Event();self.messages=ctx.Queue()
        self.lock=threading.RLock();self.process=ctx.Process(target=process_board,args=(info,str(path),self.controls,self.stop,self.messages));self.process.start()
        kind,meta=self.messages.get(timeout=40);assert kind=='ready',(kind,meta)
        self.u=meta['u'];self.table=meta['table'];self.cal=meta['cal'];self.verified=meta['verified'];self._last=None;self._error=None
    def drain(self):
        while True:
            try:kind,value=self.messages.get_nowait()
            except queue.Empty:break
            if kind=='sample':self._last=value
            elif kind=='error':self._error=value
        if not self.process.is_alive() and not self.stop.is_set():self._error=self._error or 'probe process ended unexpectedly'
    @property
    def last(self):self.drain();return self._last
    @property
    def error(self):self.drain();return self._error
    @property
    def adc(self):
        with self.controls.get_lock():return self.controls[12]
    @adc.setter
    def adc(self,value):
        with self.controls.get_lock():self.controls[12]=-1 if value is None else value
    @property
    def rx_off(self):
        with self.controls.get_lock():return bool(self.controls[13])
    @rx_off.setter
    def rx_off(self,value):
        with self.controls.get_lock():self.controls[13]=int(value)
    def p(self,a,n=1):
        z=self.last;assert z is not None
        v=[z['parameters'][str(a+i)] for i in range(n)];return v[0] if n==1 else v
    def temp(self,values):
        with self.controls.get_lock():
            for ch,temp in values.items():
                if temp is None:self.controls[ch]=-1;continue
                if temp=='fault':self.controls[ch]=0;continue
                degrees=(temp-self.cal[ch])/10;i=math.floor(degrees)+50;fraction=degrees-(i-50)
                r=self.table[i]+fraction*(self.table[i+1]-self.table[i]);self.controls[ch]=round(2.048*r/(5.1+r)/.0000625)
    def close(self):
        self.stop.set();self.process.join(20)
        if self.process.is_alive():self.process.terminate();self.process.join(5)
        self.drain()

class Bench:
    def __init__(self,action):
        self.action=action;self.path=DAY/(action+'_'+str(time.time_ns())+'.json');self.changed={};self.boards={};self.c=None;self.starting=True
        self.q=dict(started=d.now(),scope=__doc__,action=action,writes=[],input_events=[],marks=[],cases=[],restored=False)
        self.save()
        probes={p.unique_id for p in d.ConnectHelper.get_all_connected_probes(blocking=False)}
        assert all(i[1] in probes for i in BOARDS),('all three probes required',probes)
        self.c=d.client();assert self.rd(398)==self.rd(709)==self.rd(1300)==0
        self.q['original_parameters']={str(a+i):v for a,n in ((0,125),(125,125),(250,125),(375,125),(1229,60),(1298,2),(1319,81),(1830,125),(1955,67),(2680,98)) for i,v in enumerate(self.c.read_holding_registers(1,a,n))};self.save()
        for info in BOARDS:
            b=RemoteBoard(info,self.path.with_name(self.path.stem+'_'+info[0]+'.jsonl'));assert b.u not in self.boards;self.boards[b.u]=b
        assert set(self.boards)=={0,1,2}
        self.wait('baseline acquired',lambda z:bool(z) and all(b.last is not None for b in self.boards.values()),20)
        self.starting=False
    def save(self):
        temp=self.path.with_suffix('.tmp');temp.write_text(json.dumps(self.q,ensure_ascii=False,indent=2),'utf8');temp.replace(self.path)
    def rd(self,a):return self.c.read_holding_registers(1,a,1)[0]
    def write(self,a,v):
        v&=65535;old=self.rd(a)
        if old==v:return
        self.changed.setdefault(a,old);e=dict(at=d.now(),t=time.monotonic(),address=a,before=old,value=v);self.q['writes'].append(e);self.save()
        for attempt in range(5):
            try:self.c.write_single_register(1,a,v);break
            except Exception as ex:
                e.setdefault('ack_errors',[]).append(str(ex));self.save()
                if self.rd(a)==v:break
                if attempt==4:raise
                time.sleep(.3)
        self.wait('write readback '+str(a),lambda z:self.rd(a)==v,35,mark=False)
    def sample(self):
        z={}
        for u,b in self.boards.items():
            assert not b.error,b.error
            if b.last is None:return {}
            if time.monotonic()-b.last['t']>=4:
                if self.starting:return {}
                raise AssertionError(('stale board',u,time.monotonic()-b.last['t']))
            z[u]=b.last
        assert z[0]['parameters']['1300']==0
        return z
    def mark(self,label,z):
        self.q['marks'].append(dict(label=label,at=d.now(),boards={str(k):v for k,v in z.items()}));self.save()
        print('MARK',label,d.now(),[(u,v.get('gpio'),v['parameters'].get('602'),v['parameters'].get('603')) for u,v in z.items() if u],flush=True)
    def wait(self,label,pred,seconds,mark=True):
        end=time.monotonic()+seconds;notice=0
        while True:
            z=self.sample()
            if pred(z):
                if mark:self.mark(label,z)
                return z
            assert time.monotonic()<end,('timeout',label)
            if time.monotonic()-notice>25:
                print('WAIT',label,d.now(),[(u,v.get('gpio')) for u,v in z.items()],flush=True);notice=time.monotonic()
            time.sleep(.08)
    def hold(self,label,seconds):
        end=time.monotonic()+seconds
        while time.monotonic()<end:self.sample();time.sleep(.09)
        z=self.sample();self.mark(label,z);return z
    def temp(self,u,changes):
        self.boards[u].temp(changes);self.q['input_events'].append(dict(at=d.now(),t=time.monotonic(),unit=u,temperatures10=changes));self.save()
    def reset(self):
        self.write(524,0 if self.rd(524) else 1);return self.hold('normal HMI reset full transmission',12)
    def command(self,a,v):
        self.q['writes'].append(dict(at=d.now(),t=time.monotonic(),address=a,value=v,kind='self-clearing HMI command'))
        self.save();self.c.write_single_register(1,a,v)
        self.wait('manual command consumed '+str(a),lambda z:self.rd(a)==0,8,mark=False)
    def healthy_inputs(self):
        if self.action.endswith('_REAL'):
            self.hold('real physical input baseline, no ADC/NTC probe writes',3);self.reset()
            return
        for u,b in self.boards.items():
            with b.lock:b.adc=1862
            self.temp(u,{i:250 for i in range(12)} if u==0 else {0:80,1:100,2:100,3:500,4:500,5:100,6:100,7:250})
        self.hold('healthy raw inputs established',8);self.reset()
    def s05(self,repeat=False):
        self.healthy_inputs()
        for c in (0,1):
            for fault in (('none','fin') if repeat else ('none','fin','exhaust')):
                for u in (1,2):self.temp(u,{1:100,2:100,3:500,4:500})
                self.hold('S05 normal temperatures before reset',2);self.reset()
                self.wait('S05 no residual high-temperature alarm',lambda z:all(z[u]['parameters'][str(602+c)]==0 for u in (1,2)),20)
                for u in (1,2):
                    self.temp(u,{3+c:1200,**({1+c:'fault'} if fault=='fin' else {3+c:'fault'} if fault=='exhaust' else {})})
                z=self.hold('S05 comp'+str(c+1)+' '+fault,12 if repeat else 7)
                self.q['cases'].append(dict(system=c+1,failed_sensor=fault,boards={str(u):z[u] for u in (1,2)},
                    note='Actual normal main loop with raw NTC input simulation; standalone probe faults remain active; no running-load stop claim'))
                self.save()
        for u in (1,2):self.temp(u,{1:100,2:100,3:500,4:500})
        self.reset();self.q['sequence_completed']=True;self.save()
    @staticmethod
    def state(z,u):return int.from_bytes(bytes(z[u]['symbols']['PSC316DefrostState']['bytes']),'little')
    def heat_setup(self):
        self.healthy_inputs()
        # Only configure legal supply fan/valve combination, no active heater load.
        settings={125:0,126:0,127:0,128:1,129:1,248:0,332:0,333:0,334:0,
                  329:1,330:0,335:0,336:0,337:0,338:0,381:0,134:100,327:0,161:300,412:1,426:100,427:1,428:0,
                  1392:5,1393:65516,1394:100,1395:15,1396:16,1397:400,1398:2,1399:3,236:1}
        for a,v in settings.items():self.write(a,v)
        if not self.action.endswith('_REAL'):self.temp(0,{2:0})
        self.hold('heat settings and required healthy inputs propagated',15);self.reset()
        self.write(398,1)
        return self.wait('four heat compressor GPIO on',lambda z:all(all(z[u]['gpio'][:2]) and self.state(z,u)==0 for u in (1,2)),650)
    def s04_loaded(self):
        for u in (1,2):
            for c in (0,1):
                ch=2+c;a=2680+(u-1)*49+12*ch+9;local=302+12*ch+9
                before=self.hold('S04 unit'+str(u)+' system'+str(c+1)+' valid baseline',2)
                raw=before[u]['AI'][ch];assert before[u]['sensor_status'][ch]==0 and raw<2000
                self.write(a,min(2000,raw+200))
                self.wait('316 custom fault threshold received',lambda z:self.boards[u].p(local)==min(2000,raw+200),40)
                invalid=self.hold('S04 unit'+str(u)+' system'+str(c+1)+' invalid raw full12seconds',12)
                event=dict(unit=u,system=c+1,before=before[u],invalid=invalid[u],
                           missing_probe_alarm=invalid[u]['parameters'][str(610+c)]==0,
                           affected_compressor_gpio=invalid[u]['gpio'][c],pressure=invalid[u]['parameters'][str(1444+2*c)])
                self.q['cases'].append(dict(S04=event));self.save()
                self.write(a,self.changed[a]);self.wait('316 fault threshold restored',lambda z:self.boards[u].p(local)==signed(self.changed[a]),40)
                self.hold('S04 valid pressure recovery',5)
    def s02(self):
        self.heat_setup()
        if not self.action.startswith('S02_SECOND'):self.s04_loaded()
        # Each circuit is stopped by its normal disable setting, then re-enabled.
        for c in ((0,) if self.action.startswith('S02_SECOND') else (1,0)):
            u=1;a=1830+3+c
            self.write(a,1)
            stopped=self.wait('S02 unit1 system'+str(c+1)+' actual GPIO stopped',lambda z:z[1]['gpio'][c]==0 and z[1]['gpio'][1-c]==1,60)
            stop_t=stopped[1]['t'];self.hold('S02 newly stopped full5seconds',5)
            self.write(a,0)
            self.wait('S02 target re-enabled',lambda z:self.boards[1].p(168+c)==0,35)
            cmd=1323+(1-c);self.command(cmd,1)
            self.wait('S02 actual defrost entry',lambda z:self.state(z,1)==1,35)
            started=self.wait('S02 target supplements during defrost',lambda z:z[1]['gpio'][c]==1,150)
            dt=started[1]['t']-stop_t
            self.q['cases'].append(dict(S02=dict(unit=1,system=c+1,observed_off_seconds=dt,minimum_stop=self.boards[1].p(42),
                                                  stopped=stopped[1],started=started[1],below_minimum=dt<self.boards[1].p(42))))
            self.save()
            self.wait('330 both compressor feedback states4 before manual exit',lambda z:self.c.read_holding_registers(1,1555,2)==[4,4],15)
            self.command(cmd,2)
            self.wait('S02 normal60second defrost recovery finished',lambda z:self.state(z,1)==0,130)
            self.wait('S02 four heat compressors reloaded',lambda z:all(all(z[u]['gpio'][:2]) for u in (1,2)),650)
        self.s06();self.q['sequence_completed']=True;self.save()
    def s06(self):
        self.command(1323,1);self.wait('S06 unit1 active defrost',lambda z:self.state(z,1)==1,35)
        self.command(1325,1);self.hold('S06 unit2 defrost queued behind unit1',2)
        self.q['input_events'].append(dict(at=d.now(),unit=1,action='UART5 CR1 receiver disable; physical receive-path fault injection, not fault/state RAM forcing'))
        self.save()
        with self.boards[1].lock:self.boards[1].rx_off=True
        observed=[];end=time.monotonic()+5.5
        try:
            while time.monotonic()<end:
                z=self.sample()
                if self.state(z,1)==self.state(z,2)==1:
                    observed.append(z);break
                time.sleep(.045)
        finally:
            with self.boards[1].lock:self.boards[1].rx_off=False
        self.q['cases'].append(dict(S06=dict(simultaneous_active_observed=bool(observed),samples=[{str(k):v for k,v in z.items()} for z in observed],
                   limitation='Receiver peripheral deliberately masked; relay GPIO and active states measured, not real refrigeration load')));self.save()
        self.hold('S06 RX restored',2)
        for u,a in ((1,1323),(2,1325)):
            if self.state(self.sample(),u)==1:
                self.wait('S06 actual unit online and active defrost feedback restored',
                    lambda z:z[0]['symbols']['UnitCommErr']['bytes'][2*u:2*u+2]==[0,0]
                        and 4 in self.c.read_holding_registers(1,1555+70*(u-1),2),30)
                self.command(a,2)
        self.wait('S06 both defrost lifecycles ended',lambda z:all(self.state(z,u)==0 for u in (1,2)),240)
    def close(self):
        try:
            if self.c:
                if 398 in self.changed:
                    self.write(398,0)
                    try:
                        self.wait('normal stop all outdoor compressor fan and valve GPIO off',lambda z:z[0]['parameters']['709']==0 and all(not any(z[u]['gpio']) and not any(z[u]['DA']) for u in (1,2)),650)
                    except BaseException:
                        self.q['cleanup_probe_error']=traceback.format_exc();self.save()
                        # Keep normal-stop/minimum-run sequence even if SWD failed.
                        end=time.monotonic()+650;notice=0
                        while True:
                            step=self.rd(709);states=self.c.read_holding_registers(1,1555,2)+self.c.read_holding_registers(1,1625,2)
                            if step==0 and not any(states):break
                            assert time.monotonic()<end,('COM6 fallback normal-stop timeout',step,states)
                            if time.monotonic()-notice>25:print('COM6 cleanup normal stop',step,states,flush=True);notice=time.monotonic()
                            time.sleep(.3)
                for a,v in reversed(list(self.changed.items())):
                    if a!=398:self.write(a,v)
                if self.boards and not any(b.error for b in self.boards.values()):self.hold('settings restored before physical input release',2)
                self.q['restoration_differences']={str(a):[v,self.rd(a)] for a,v in self.changed.items() if a!=398 and self.rd(a)!=v}
                self.q['restored']=not self.q['restoration_differences']
        except BaseException:self.q['cleanup_error']=traceback.format_exc();raise
        finally:
            for b in self.boards.values():b.close()
            if self.c:self.c.close()
            self.q['finished']=d.now();self.save()

def main():
    p=argparse.ArgumentParser();p.add_argument('action',choices=('S05','S05_repeat','S02_S04_S06','S02_S04_S06_REAL','S02_SECOND_S06_REAL'));args=p.parse_args();b=Bench(args.action)
    try:b.s05(repeat=args.action=='S05_repeat') if args.action.startswith('S05') else b.s02()
    except BaseException:b.q['error']=traceback.format_exc();b.save();raise
    finally:b.close()
    print('EVIDENCE',b.path,flush=True)

if __name__=='__main__':main()
