"""Extra requested live viewing cycle; same safe normal heating setup and cleanup."""
import traceback
import board_manual_defrost_v1083_20261127 as m

m.DAY=m.DAY/'现场观察追加'
m.base.DAY=m.DAY

class Observe(m.Bench):
    def run(self):
        self.setup();self.wr(398,1);self.load('viewing cycle normal heating ready')
        self.manual(4,2,True,6)
        self.wait('LIVE VIEW unit4 both feedback4',lambda z:self.state(4)==1
            and self.both(4) and z['unit_mirrors']['4'][5:7]==[4,4],35)
        print('LIVE_DEFROST_NOW UNIT4 1765=4 1766=4 HOLD60S',flush=True)
        self.hold('LIVE VIEW60s unit4 feedback4',60,lambda z:self.state(4)==1
            and self.both(4) and z['unit_mirrors']['4'][5:7]==[4,4])
        self.manual(4,2,False,16);self.recover(4,'viewing cycle')
        self.log['sequence_completed']=True;self.save()

def main():
    b=Observe()
    try:b.run()
    except BaseException:b.log['error']=traceback.format_exc();b.save();raise
    finally:b.finish()
    print('LIVE VIEWING CYCLE RESTORED',flush=True)

if __name__=='__main__':main()
