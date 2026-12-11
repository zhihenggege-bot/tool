"""Final production V10.87: five N0, five negative and five Z0 cancellations.

Physical room input, isolated power loads, declared316 raw pressure input only.
No fault/output/demand/timer writes. Includes actual startup, Z0 hold while
running and180s minimum-run unloading. All ordinary parameter changes restored.
"""
import math
import time
import traceback
import board_pid_fraction_v1086_20261202 as fraction
from build_pid_deadband_v1087_20261202 import OUT,DAY

main=fraction.main
main.OUT=OUT;main.DAY=DAY;main.prior.DAY=DAY
main.s.IMAGE_NAMES['330']='PSC330_V10.87_PRODUCTION'


class Bench(main.Bench):
    def fractions(self):
        for repeat in range(1,6):
            found=None
            for attempt in range(1,4):
                before=self.boards[0].last;p=before['parameters']
                target=p['738']-math.ceil(p['874']/(1+p['412']/p['417']))
                assert 265<=target<=299,(p['738'],p['874'],target)
                main.prior.Bench.write(self,160,target)
                deadline=time.monotonic()+7
                self.phase=f'V1087 N0 positive fraction repeat{repeat} attempt{attempt}'
                while time.monotonic()<deadline:
                    z=self.sample();self.healthy(z)
                    raw=self.boards[0].last;private=raw['pid_private']
                    assert private['nCool1000']==0 and self.count(z)==self.requested(z)==0,('fraction stimulus changed integer demand',z,private)
                    if private['lastZCool']>0 and raw['parameters']['881']==0:
                        found=dict(before=before,sample=raw,private=private,target=target);break
                    time.sleep(.12)
                main.prior.Bench.write(self,160,300)
                self.hold(f'V1087 fraction{repeat} negative baseline',10,self.no_start)
                if found:break
            assert found,('positive fractional condition not established',repeat)
            self.q['cases'].append(dict(label=f'positive fractional N0 repetition{repeat}',passed=True,**found));self.save()

    def cancels(self):
        self.write(258,120)
        for repeat in range(1,6):
            for kind in ('negative','deadband'):
                self.write(160,80)
                request=self.wait(f'V1087 {kind}{repeat} pending request',lambda z:self.requested(z)>0,50)
                assert self.count(request)==0,request
                self.hold(f'V1087 {kind}{repeat} genuine preparation',3,self._check_preparing)
                if kind=='deadband':
                    room=self.boards[0].last['parameters']['738']
                    assert 160<=room<=300,room
                    main.prior.Bench.write(self,160,room)
                else:main.prior.Bench.write(self,160,300)
                cancelled=self.wait(f'V1087 {kind}{repeat} target0 cancels pending',
                    lambda z:z['indoor']['p']['881']==0 and self.requested(z)==0,15)
                self.no_start(cancelled)
                observed=[]
                def check(z):
                    self.no_start(z)
                    if kind=='deadband':
                        raw=self.boards[0].last
                        assert raw['pid_private']['lastZCool']==0 and raw['parameters']['881']==0,('Z0 condition lost',raw)
                        observed.append(dict(at=raw['at'],private=raw['pid_private'],target=raw['parameters']['881'],requests=raw['requests']))
                self.hold(f'V1087 {kind}{repeat} remains cancelled',5,check)
                self.q['cases'].append(dict(label=f'{kind} cancellation repetition{repeat}',request=request,
                    cancelled=cancelled,observed=observed,passed=True));self.save()
                main.prior.Bench.write(self,160,300)
                self.hold(f'V1087 {kind}{repeat} baseline recovered',5,self.no_start)
        self.write(258,self.q['original_config']['258'])

    def running(self):
        self.write(160,80)
        started=self.wait('V1087 real compressor starts after original preopening',lambda z:self.count(z)>0,160)
        assert self.count(started)==1,started
        room=self.boards[0].last['parameters']['738']
        main.prior.Bench.write(self,160,room)
        self.wait('V1087 running Z0 target holds actual1',lambda z:self.boards[0].last['pid_private']['lastZCool']==0 and z['indoor']['p']['881']==1,15)
        def check(z):
            assert self.count(z)==1 and self.requested(z)==1 and z['indoor']['p']['881']==1,('running Z0 output not retained',z)
        held=self.hold('V1087 Z0 preserves running compressor',12,check)
        main.prior.Bench.write(self,160,300)
        self.wait('V1087 negative demand target0 while minimumRUN remains active',lambda z:z['indoor']['p']['881']==0,20)
        stopped=self.wait('V1087 original180s minimumRUN unload',lambda z:self.count(z)==0,240)
        elapsed=stopped['t']-started['t']
        assert elapsed>=179,('minimum run too short',elapsed)
        self.q['cases'].append(dict(label='V1087 actual start Z0 hold and minimumRUN',start=started,
            running_Z0=held,stop=stopped,observed_seconds=elapsed,passed=True));self.save()
        self.hold('V1087 final no-demand no-restart observation',30,self.no_start)

    def run(self):
        self.q['scope']=__doc__;self.save()
        main.prior.Bench.write(self,160,300)
        self.write(398,1)
        self.wait('V1087 normal startup',lambda z:z['indoor']['p']['709']==2,90)
        self.hold('V1087 stable no-demand baseline',15,self.no_start)
        self.fractions();self.cancels();self.running()
        self.q['sequence_completed']=True;self.save()


def run():
    b=Bench()
    try:b.run()
    except BaseException:b.q['error']=traceback.format_exc();b.save();raise
    finally:b.close()
    b.q['passed']=bool(b.q.get('sequence_completed') and b.q['restored']);b.save()
    print('FINAL V10.87 FIVE-REPEAT REGRESSION PASS',b.path,flush=True)


if __name__=='__main__':run()
