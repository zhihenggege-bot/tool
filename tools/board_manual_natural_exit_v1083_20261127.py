"""Manual entry, natural timeout/temperature exit; never sends command2."""
import traceback
import time
import board_manual_defrost_v1083_20261127 as m

m.DAY=m.DAY/'手动进入自动退出补测'
m.base.DAY=m.DAY

class NaturalExit(m.Bench):
    def run(self):
        self.setup()
        self.wr(1398,2);self.wr(1399,3)
        self.wait('2min positive 3min negative timing propagated',lambda z:
            all(v['settings'][26:28]==[2,3] for v in self.last.values()),50)
        self.wr(398,1);self.load('natural-exit test normal heating loaded')
        # Positive ambient/low fins isolate the time limit from the temperature limit.
        self.manual(4,2,True,6)
        self.wait('LIVE unit4 manual defrost awaiting natural120s timeout',lambda z:
            self.state(4)==1 and self.both(4) and z['unit_mirrors']['4'][5:7]==[4,4],35)
        self.mark('TIMEOUT entry confirmed; NO manual exit command')
        self.wait('unit4 natural timeout recovery',lambda z:self.state(4)==2,145)
        assert not any(self.last[4]['gpio'][:2])
        self.mark('TIMEOUT both compressors stopped naturally')
        self.recover(4,'natural120s timeout')
        self.log['cases'].append(dict(unit=4,type='positive ambient timeout',setting_address=1398,minutes=2,manual_exit=False))
        self.save()
        # Unit1 stayed in heat, so it can start the second independent cycle now.
        self.manual(1,1,True,16)
        self.wait('LIVE unit1 manual defrost temperature-exit trial',lambda z:
            self.state(1)==1 and self.both(1) and z['unit_mirrors']['1'][5:7]==[4,4],35)
        self.hold('both fins10C below40C end threshold',8,lambda z:self.state(1)==1 and self.both(1))
        self.temp(1,{1:410})
        self.wait('fin1 above40C stops circuit1 only',lambda z:
            self.state(1)==1 and self.last[1]['gpio'][:2]==[0,1],15)
        self.hold('circuit2 remains in defrost with fin2=10C',5,
            lambda z:self.state(1)==1 and self.last[1]['gpio'][:2]==[0,1])
        self.temp(1,{2:410})
        self.wait('fin2 above40C naturally stops last circuit',lambda z:self.state(1)==2,15)
        self.mark('TEMPERATURE group exited WITHOUT manual exit command')
        self.temp(1,{1:100,2:100})
        self.recover(1,'natural temperature exit')
        self.log['cases'].append(dict(unit=1,type='temperature sequential exit',setting_address=1397,threshold10=400,manual_exit=False))
        assert all(v['value']==1 for v in self.log['manual_commands'])
        self.log['sequence_completed']=True;self.save()

def main():
    b=NaturalExit()
    try:b.run()
    except BaseException:b.log['error']=traceback.format_exc();b.save();raise
    finally:b.finish()
    print('MANUAL ENTRY NATURAL EXIT SEQUENCE RESTORED',flush=True)

if __name__=='__main__':main()
