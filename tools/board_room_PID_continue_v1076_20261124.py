"""Continue per-circuit capacity test, retain actual-count119 display defect."""
import traceback
import board_room_PID_v1076_20261124 as b


def main():
    b.DAY=b.DAY/'逐路输出继续测试'
    bench=b.Bench()
    try:
        bench.log['retained_issue']='Actual count119 is clamped by legacy max2; use recorded physical MCU output per circuit for capacity acceptance. No firmware changes.'
        for a,v in {125:0,127:0,248:0,332:0,333:0,334:0,160:240}.items():
            if bench.rd(a)!=[v]:bench.wr(a,v)
        bench.temperature(280)
        bench.wait('room28 set24 all4 outputs loaded',lambda z:z['target']==4
            and all(o['gpio'][:2]==[1,1] for o in z['outdoor']),timeout=650,hold=10)
        bench.temperature(200)
        bench.wait('room20 set24 outputs unload all4',lambda z:z['target']==0
            and all(o['gpio'][:2]==[0,0] for o in z['outdoor']),timeout=650,hold=8)
        bench.temperature(280)
        bench.wait('room28 set24 outputs reload all4',lambda z:z['target']==4
            and all(o['gpio'][:2]==[1,1] for o in z['outdoor']),timeout=650,hold=10)
        bench.log['sequence_completed']=True
    except BaseException:bench.log['error']=traceback.format_exc();bench.save();raise
    finally:bench.finish()
    bench.log.update(passed=True,capacity_outputs_passed=True,actual_count119_accepted=False)
    bench.save()
    print('ROOM PID OUTPUT SEQUENCE PASS;119 display defect retained;parameters restored',flush=True)


if __name__=='__main__':main()
