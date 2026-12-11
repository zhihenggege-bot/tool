"""Two direct board cases: positive fractional PID delta at integer N=0.

Physical room NTC remains untouched. Ordinary setpoint changes provide error
steps; only316 raw pressure acquisition is simulated as in the main regression.
Read private PID state from current AXF DWARF; no controller state writes.
"""
import json
import math
import time
import traceback
import board_pid_zero_v1086_20261202 as main

ParentCapture=main.CaptureBoard


class Capture(ParentCapture):
    def snapshot(self,gap):
        z=super().snapshot(gap)
        if self.indoor:
            if not hasattr(self,'private'):
                self.private={}
                for cu in self.fw.elf.get_dwarf_info().iter_CUs():
                    for die in cu.iter_DIEs():
                        name=die.attributes.get('DW_AT_name')
                        if die.tag!='DW_TAG_subprogram' or not name or name.value!=b'SysNergryAction_PID':continue
                        for v in die.iter_children():
                            name=v.attributes.get('DW_AT_name');loc=v.attributes.get('DW_AT_location')
                            if name and loc and isinstance(loc.value,list) and len(loc.value)==5 and loc.value[0]==3:
                                self.private[name.value.decode()]=int.from_bytes(bytes(loc.value[1:]),'little')
            z['pid_private']={n:int.from_bytes(bytes(self.t.read_memory_block8(self.private[n],w)),'little',signed=True)
                              for n,w in (('nCool1000',4),('lastZCool',4),('coolResidualMilli',8))}
        return z


main.s.Board=Capture


class Bench(main.Bench):
    def run(self):
        self.q['scope']=__doc__;self.save()
        main.prior.Bench.write(self,160,300)
        self.write(398,1)
        self.wait('fraction case ordinary startup',lambda z:z['indoor']['p']['709']==2,90)
        self.hold('fraction case steady negative demand baseline',20,self.no_start)
        checks=[]
        for repeat in (1,2):
            first=None
            for attempt in range(1,4):
                previous=self.boards[0].last
                e=previous['parameters']['874'];room=previous['parameters']['738']
                # Choose a small positive differential step with tiny positive
                # net increment: Enew-Eprev + T/Ti*Enew near zero above it.
                kp=previous['parameters']['416'];ti=previous['parameters']['417'];period=previous['parameters']['412']
                assert kp==5 and ti==100 and period==5
                new_error=math.ceil(e/(1+period/ti))
                target=room-new_error
                assert 270<=target<=299,(e,room,target)
                main.prior.Bench.write(self,160,target)
                self.phase=f'fraction repeat{repeat} attempt{attempt}'
                end=time.monotonic()+7
                while time.monotonic()<end:
                    z=self.sample();self.healthy(z)
                    raw=self.boards[0].last
                    private=raw['pid_private'];p=raw['parameters']
                    assert private['nCool1000']==0 and self.requested(z)==0 and self.count(z)==0,('Integer demand rose; retain test as stimulus mismatch',z,private)
                    if private['lastZCool']>0 and p['880']==p['881']==0:
                        first=dict(sample=raw,private=private,target=target,previous=previous)
                        break
                    time.sleep(.1)
                main.prior.Bench.write(self,160,300)
                self.hold(f'fraction repeat{repeat} restore negative demand baseline',12,self.no_start)
                if first:break
            assert first,('Positive fractional delta not established',repeat)
            self.q['cases'].append(dict(label=f'positive fractional delta N0 target0 repetition{repeat}',passed=True,**first));self.save()
            checks.append(first)
        self.q['fraction_repetitions']=len(checks)
        self.q['sequence_completed']=True;self.save()


def run():
    b=Bench()
    try:b.run()
    except BaseException:b.q['error']=traceback.format_exc();b.save();raise
    finally:b.close()
    b.q['passed']=bool(b.q.get('sequence_completed') and b.q['restored']);b.save()
    print('POSITIVE FRACTION N0 BOARD PASS',b.path,flush=True)


if __name__=='__main__':run()
