"""User-requested repeated regression: total five key cases / five real starts.

Adds3 fractional cases,3 cancellations and4 actual starts to earlier2/2/1.
Target each of the four circuits using normal330 compressor enable settings;
all configuration restored. Normal protections, formal timing, isolated loads.
Physical330 room NTC, simulated316 raw pressure acquisition; no control forcing.
"""
import math
import time
import traceback
import board_pid_fraction_v1086_20261202 as frac

main=frac.main


class Bench(frac.Bench):
    def normal_enable(self,address,value):
        assert 250<=address<=253
        old=self.rd(address)
        if old==value:return
        self.changed.setdefault(address,old)
        event=dict(at=main.now(),address=address,before=old,value=value)
        self.q['writes'].append(event);self.save()
        self.c.write_single_register(1,address,value)
        assert self.rd(address)==value,(address,value)
        event['readback_verified']=True;self.save()

    def fraction_cases(self):
        for repeat in (3,4,5):
            first=None
            for attempt in range(1,4):
                before=self.boards[0].last;p=before['parameters']
                target=p['738']-math.ceil(p['874']/(1+p['412']/p['417']))
                assert 270<=target<=299,(p['738'],p['874'],target)
                main.prior.Bench.write(self,160,target)
                self.phase=f'fraction repetition{repeat} attempt{attempt}'
                deadline=time.monotonic()+7
                while time.monotonic()<deadline:
                    z=self.sample();self.healthy(z)
                    raw=self.boards[0].last;private=raw['pid_private']
                    assert self.count(z)==self.requested(z)==0 and private['nCool1000']==0,('stimulus did not remain zero demand',z,private)
                    if private['lastZCool']>0 and raw['parameters']['880']==raw['parameters']['881']==0:
                        first=dict(before=before,positive=raw,private=private,target=target);break
                    time.sleep(.12)
                main.prior.Bench.write(self,160,300)
                self.hold(f'fraction repetition{repeat} negative baseline recovery',12,self.no_start)
                if first:break
            assert first,('positive fractional condition not established',repeat)
            self.q['cases'].append(dict(label=f'positive fractional N0 target0 repetition{repeat}',passed=True,**first));self.save()

    def cancel_cases(self):
        self.write(258,120)
        for repeat in (3,4,5):
            self.write(160,80)
            req=self.wait(f'pending repetition{repeat} positive demand',lambda z:self.requested(z)>0,45)
            self.hold(f'pending repetition{repeat} EEV preparation',8,self._check_preparing)
            self.write(160,160)
            zero=self.wait(f'pending repetition{repeat} demand withdrawal',lambda z:self.requested(z)==0 and z['indoor']['p']['881']==0,20)
            self.no_start(zero)
            self.hold(f'pending repetition{repeat} stays cancelled',12,self.no_start)
            self.q['cases'].append(dict(label=f'pending cancellation repetition{repeat}',request=req,cancelled=zero,passed=True));self.save()
        self.write(258,self.q['original_config']['258'])

    def real_cycles(self):
        # Earlier main case covered1/1. Complete1/2,2/1,2/2 then repeat1/1.
        for repeat,(unit,comp) in enumerate(((1,1),(2,0),(2,1),(1,0)),start=2):
            self.hold(f'real cycle{repeat} no-demand baseline',5,self.no_start)
            for address in range(250,254):self.normal_enable(address,int(address==250+2*(unit-1)+comp))
            self.hold(f'real cycle{repeat} normal enable transfer',5,self.no_start)
            self.write(160,80)
            on=self.wait(f'real cycle{repeat} unit{unit} compressor{comp+1} start',
                         lambda z:z['outdoor'][str(unit)]['gpio'][comp]==1,180)
            assert self.count(on)==1,on
            self.write(160,160)
            zero=self.wait(f'real cycle{repeat} demand0 with actual output retained',
                           lambda z:z['indoor']['p']['881']==0,40)
            assert self.count(zero)==1,zero
            stop=self.wait(f'real cycle{repeat} minimum180s normal unload',lambda z:self.count(z)==0,240)
            elapsed=stop['outdoor'][str(unit)]['capture_t']-on['outdoor'][str(unit)]['capture_t']
            assert elapsed>=179,('minimum run too short',elapsed)
            self.hold(f'real cycle{repeat} no-demand no-restart observation',20,self.no_start)
            self.q['cases'].append(dict(label=f'real cycle{repeat} unit{unit} compressor{comp+1}',unit=unit,compressor=comp+1,
                start=on,zero_target=zero,stop=stop,observed_seconds=elapsed,passed=True));self.save()
            print('REAL CYCLE PASS',repeat,'unit',unit,'comp',comp+1,'run',elapsed,flush=True)

    def run(self):
        self.q['scope']=__doc__;self.save()
        main.prior.Bench.write(self,160,300)
        self.write(398,1)
        self.wait('repeated tests ordinary startup',lambda z:z['indoor']['p']['709']==2,90)
        self.hold('repeated tests stable no-demand baseline',15,self.no_start)
        self.fraction_cases();self.cancel_cases();self.real_cycles()
        self.q['sequence_completed']=True;self.save()

    def close(self):
        try:
            self.write(398,0)
            self.wait('repeat final normal stop before enables restored',lambda z:z['indoor']['p']['709']==0 and self.count(z)==0,240,healthy=False)
            extra={a:v for a,v in self.changed.items() if 250<=a<=253}
            for a,v in extra.items():self.normal_enable(a,v)
            self.q['enable_restore_differences']={str(a):[v,self.rd(a)] for a,v in extra.items() if self.rd(a)!=v}
            for a in extra:self.changed.pop(a)
        finally:super().close()


def run():
    b=Bench()
    try:b.run()
    except BaseException:b.q['error']=traceback.format_exc();b.save();raise
    finally:b.close()
    b.q['passed']=bool(b.q.get('sequence_completed') and b.q['restored'] and not b.q['enable_restore_differences']);b.save()
    print('USER REQUESTED FIVE-REPEAT REGRESSION PASS',b.path,flush=True)


if __name__=='__main__':run()
