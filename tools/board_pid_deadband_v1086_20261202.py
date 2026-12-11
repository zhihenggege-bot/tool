"""Investigate Z=0 / displayed target0 while an idle start remains requested.

Uses ordinary setpoint changes, formal normal mode, physical330 room NTC and
declared316 raw pressure simulation. First case retains ordinary arrival wait
to observe whether an actual start follows; second case uses120s to contain it.
Restore original settings.
This is a defect investigation, not a product acceptance pass.
"""
import time
import traceback
import board_pid_fraction_v1086_20261202 as frac

main=frac.main


class Bench(main.Bench):
    def run(self):
        self.q.update(scope=__doc__,purpose='investigate_Z0_pending_start',acceptance_passed=False,
            issue_type='displayed_target_vs_retained_pending_request',
            distinction='N remains positive in this case. Do not classify it as the previously fixed N=0 false-load defect.',
            control_policy_interpretation='Review Z=0 hold semantics separately from the confirmed display/request mismatch.')
        main.prior.Bench.write(self,160,300)
        self.write(258,self.q['original_config']['258']);self.write(398,1)
        self.wait('deadband investigation normal startup',lambda z:z['indoor']['p']['709']==2,90)
        self.hold('deadband investigation negative baseline',15,self.no_start)
        for repeat in (1,2):
            self.write(258,self.q['original_config']['258'] if repeat==1 else 120)
            self.write(160,80)
            req=self.wait(f'deadband{repeat} existing pending start',lambda z:self.requested(z)>0,50)
            assert self.count(req)==0,req
            room=self.boards[0].last['parameters']['738']
            assert 160<=room<=300,('room outside legal setpoint range',room)
            main.prior.Bench.write(self,160,room)
            matched=self.wait(f'deadband{repeat} Z0 target0 with pending request',
                lambda z:z['indoor']['p']['881']==0 and self.boards[0].last['pid_private']['lastZCool']==0,15)
            samples=[]
            def inspect(z):
                assert self.count(z)==0,('EEV wait did not contain pending startup',z)
                raw=self.boards[0].last
                assert raw['pid_private']['lastZCool']==0 and z['indoor']['p']['881']==0,('deadband condition was lost',raw)
                assert self.requested(z)>0,('pending request was cancelled; candidate not reproduced',z)
                samples.append(dict(at=z['at'],pid_private=raw['pid_private'],requests=z['indoor']['requests'],
                                    target=z['indoor']['p']['881'],room=z['indoor']['p']['738'],setpoint=z['indoor']['p']['739']))
            held=self.hold(f'deadband{repeat} inconsistent target/request sustained',3 if repeat==1 else 8,inspect)
            actual_start=None
            if repeat==1:
                actual_start=self.wait('deadband1 pending request subsequently starts actual GPIO',lambda z:self.count(z)>0,50)
            main.prior.Bench.write(self,160,300)
            cancelled=self.wait(f'deadband{repeat} negative decision reduces target',
                lambda z:(repeat==1 or self.requested(z)==0) and z['indoor']['p']['881']==0,15)
            if repeat==1:
                stopped=self.wait('deadband1 normal minimum-run unload after negative demand',lambda z:self.count(z)==0,240)
            else:
                stopped=None
                self.no_start(cancelled)
            self.hold(f'deadband{repeat} cancellation recovered',8,self.no_start)
            self.q['cases'].append(dict(label=f'Z0 pending-start mismatch repetition{repeat}',
                defect_reproduced=True,acceptance_passed=False,request=req,deadband=matched,
                held=held,samples=samples,actual_start=actual_start,stopped=stopped,recovered=cancelled));self.save()
        self.q['defect_reproduced']=True
        self.q['sequence_completed']=True;self.save()


def run():
    b=Bench()
    try:b.run()
    except BaseException:b.q['error']=traceback.format_exc();b.save();raise
    finally:b.close()
    b.q.update(passed=False,test_execution_passed=bool(b.q.get('sequence_completed') and b.q['restored']))
    b.save();print('Z0 PENDING-START MISMATCH BOARD REPRODUCED; NOT AN ACCEPTANCE PASS',b.path,flush=True)


if __name__=='__main__':run()
