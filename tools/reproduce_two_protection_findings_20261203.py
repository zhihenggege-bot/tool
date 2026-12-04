"""Reproduce only active LP reset and running exhaust-probe hold, no firmware edits.

Isolated relay loads authorized today. Production timing untouched. Input stimuli
are ordinary HMI polarity/temperature settings and raw NTC acquisition only.
"""
import json
import struct
import threading
import time
import traceback
import board_s01_fault_repeat_20261203 as prior
import board_s01_ntc_20261203 as ntc
from build_s01_ntc_20261203 import R

DAY=R/'测试证据/低压复位及排气探头两项复现_20261203'
DAY.mkdir(exist_ok=True)
base=prior.base
for m in (prior,prior.normal,prior.normal.previous,prior.normal.previous.previous,ntc,base):m.DAY=DAY


class Capture(prior.Capture):
    def __init__(self,b,name,dense=False):
        self.dense=dense;self.micro=[];self.micro_stream=None
        super().__init__(b,name)

    def diagnostic(self,where):
        a=self.sy['SensorErrCount'][0]+9*4
        r=dict(at=base.d.now(),t=time.monotonic(),where=where,
            raw3=self.b.words(self.t,self.sy['NTC_AD'][0]+6,1)[0],
            status9=self.b.mem(self.t,self.sy['SensorStatus'][0]+9,1)[0],
            count9=int.from_bytes(self.b.mem(self.t,a,4),'little'),
            err9=self.b.mem(self.t,self.sy['SensorErr'][0]+9,1)[0],
            alarm615=self.p(615),reset1402=self.p(1402))
        self.micro.append(r)
        if self.micro_stream is None:
            self.micro_stream=self.path.with_name(self.path.stem+'_高速保护链.jsonl').open('x',encoding='utf8',buffering=1)
        self.micro_stream.write(json.dumps(r,ensure_ascii=False,separators=(',',':'))+'\n')
        return r

    def sample(self,gap):
        before=self.diagnostic('before_sample')
        row=ntc.RawStimulus.sample(self,gap) if self.dense else super().sample(gap)
        row['protection_before']=before
        row['protection_after']=self.diagnostic('after_sample')
        row['dense']=self.dense
        return row

    def worker(self):
        try:
            last=time.monotonic();full_at=sample_at=0;maxgap=0
            while not self.stop.is_set():
                with self.lock:
                    now=time.monotonic();maxgap=max(maxgap,now-last);last=now
                    self.diagnostic('pre_injection')
                    if not self.release:
                        packed=list(struct.pack('<'+'H'*self.n,*self.values))
                        if now-full_at>=.025:
                            self.t.write_memory_block8(self.sy['ADbuffer'][0],packed)
                            self.t.write_memory_block8(self.sy['NTC_Val_Filter'][0],
                                list(struct.pack('<'+'H'*(self.n*20),*(v for v in self.values for _ in range(20)))))
                            full_at=now
                        self.t.write_memory_block8(self.sy['NTC_AD'][0],packed);self.t.flush()
                    if now>=sample_at:
                        self.last=self.sample(maxgap);self.rows.append(self.last)
                        self.stream.write(json.dumps(self.last,ensure_ascii=False,separators=(',',':'))+'\n')
                        sample_at=time.monotonic()+.2;maxgap=0
                self.stop.wait(.008)
        except BaseException:self.error=traceback.format_exc()

    def close(self):
        super().close()
        if self.micro_stream:self.micro_stream.close()


class Bench(prior.Bench):
    def __init__(self):
        super().__init__()
        self.q.update(scope=__doc__,findings=[],probe_trials=[]);self.save()

    def start_heat(self):
        self.write(236,1);self.write(495,-100);self.write(161,310);self.ambient_target(165)
        self.wait('original300s heating ambient qualification',lambda z:all(
            v['symbols']['AmbientPermitTiming'][4] and v['tick']-
            int.from_bytes(bytes(v['symbols']['AmbientPermitTick'][32:40]),'little')>=300000
            for v in z['outdoor'].values()),340,healthy=False)
        self.write(398,1)
        self.prepare('LP1 reproduction',low=True)

    def lp(self):
        self.allow_fault=True
        before=self.sample();old=self.rd(3);self.write(3,1-old)
        onset=self.wait('LP1 active both boards alarm and GPIO off',lambda z:all(
            v['p']['600']==1 and v['gpio'][0]==v['gpio'][4]==0 for v in z['outdoor'].values()),35,healthy=False)
        self.hold('active LP held before normal reset',4)
        self.reset()
        cleared=self.wait('normal reset clears still active LP',lambda z:all(
            v['p']['600']==0 and v['X_01']==[1] for v in z['outdoor'].values()),25,healthy=False)
        restarted=self.wait('observe actual restart while LP input still active minimumOFF120 intact',lambda z:all(
            v['gpio'][0]==1 and v['X_01']==[1] and v['p']['600']==0 for v in z['outdoor'].values()),300,healthy=False)
        retripped=self.wait('LP detected again after original startup mask60 plus confirm5',lambda z:all(
            v['gpio'][0]==0 and v['p']['600']==1 and v['X_01']==[1] for v in z['outdoor'].values()),100,healthy=False)
        self.q['findings'].append(dict(id='LP_RESET',before=before,onset=onset,cleared=cleared,
            restarted=restarted,retripped=retripped,reproduced=True));self.save()
        self.write(3,old)
        self.wait('physical LP interpretation restored',lambda z:all(v['X_01']==[0] for v in z['outdoor'].values()),30,healthy=False)
        self.reset()
        self.wait('LP recovered alarms clear',self.all_healthy,45,healthy=False)
        self.hold('reset forwarding window expired before probe trial',15)

    def probe(self,dense,seconds=75):
        label='dense running probe' if dense else 'original multi-probe capture running probe'
        self.prepare(label)
        self.allow_fault=True
        self.active=Capture(self,'外机2',dense)
        self.q['raw_captures'].append(dict(name='外机2',path=self.active.path.name,original_raw=self.active.original))
        self.active.temp(3,'invalid_raw0')
        rows=self.raw_hold(label,seconds)
        after=[r for r in rows if r['t']>=rows[0]['t']+8]
        falls=[dict(before=a,after=b) for a,b in zip(rows,rows[1:]) if a['parameters']['615']==1 and b['parameters']['615']==0]
        self.q['probe_trials'].append(dict(label=label,dense=dense,trace=self.active.path.name,
            rows=len(rows),held=all(r['parameters']['615']==1 for r in after),alarm_falls=falls,
            normal_status_micro=[r for r in self.active.micro if r['status9']==0],
            count_drops=[dict(before=a,after=b) for a,b in zip(self.active.micro,self.active.micro[1:])
                if a['count9']>b['count9'] and b['t']>rows[0]['t']+8]))
        self.save();print('PROBE TRIAL',label,'falls',len(falls),'healthy micro',sum(r['status9']==0 for r in self.active.micro),flush=True)
        self.release_raw();self.reset()
        self.wait('probe physical recovery fault clear',self.all_healthy,45,healthy=False)
        self.hold('reset forwarding window expired',15)

    def close(self):
        # Normal-stop first, then original cooling mode, then original ambient
        # offsets: avoid a false heating lockout while restoring warm inputs.
        try:
            if self.active:self.release_raw()
            self.allow_fault=True
            for a in range(2,10):
                if a in self.changed:self.write(a,self.changed[a])
            self.reset();self.wait('cleanup deliberate alarms clear',self.all_healthy,45,healthy=False)
            self.normal_stop('diagnostics complete')
            if 236 in self.changed:
                self.write(236,self.changed[236])
                self.wait('original cooling mode received before ambient restore',lambda z:all(
                    v['p']['1']==0 for v in z['outdoor'].values()),30,healthy=False)
        finally:super().close()


def main():
    b=None
    try:
        b=Bench();print('REPRODUCTION START',b.path,flush=True)
        b.start_heat();b.lp();b.probe(False);b.probe(True)
        b.q['sequence_completed']=True;b.save()
    except BaseException:
        if b:b.q['error']=traceback.format_exc();b.save()
        raise
    finally:
        if b:b.close()
    print('REPRODUCTION FINISHED',b.path,flush=True)


if __name__=='__main__':main()
