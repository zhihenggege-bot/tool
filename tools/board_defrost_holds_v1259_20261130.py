"""Stopped-board full60/30s condition holds and interruption reset. No load start."""
import json,struct,time,traceback
from pathlib import Path
import board_defrost_clock_v1259_20261130 as b
import deploy_production_v1064_v1246_20261118 as d
from diagnose_manual_do_20261126 import read_params
DAY=Path(__file__).resolve().parents[1]/'测试证据/化霜条件完整计时_V1259_20261130_第2轮'
b.DAY=DAY;b.base.DAY=DAY
def worker(board, sy, controls, stop, messages, dest):
    ss=None
    try:
        ss=d.ConnectHelper.session_with_chosen_probe(unique_id=board[1],target_override=board[2],
            options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000})
        ss.open();t=ss.target;p=sy['Parameter'][0]
        station=t.read16(p+394)
        table=struct.unpack('<201f',bytes(t.read_memory_block8(sy['NTCtable'][0],804)))
        cal=[struct.unpack('<h',bytes(t.read_memory_block8(p+2*(493-i),2)))[0] for i in range(8)]
        messages.put(('ready',dict(station=station,table=table,cal=cal)))
        previous=time.monotonic();gap=0;next_read=0;began=previous
        with Path(dest).open('x',encoding='utf8',buffering=1) as stream:
            while not stop.is_set():
                assert time.monotonic()-began<13500,'input fixture absolute duration limit'
                with controls.get_lock():active={i:v for i,v in enumerate(controls[:]) if v>=0}
                for ch,v in active.items():
                    t.write16(sy['ADbuffer'][0]+ch*2,v)
                    t.write_memory_block8(sy['NTC_Val_Filter'][0]+40*ch,list(struct.pack('<20H',*([v]*20))))
                    t.write16(sy['NTC_AD'][0]+ch*2,v)
                t.flush();now=time.monotonic();gap=max(gap,now-previous);previous=now
                if now>=next_read:
                    pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
                    z=dict(at=d.now(),t=now,station=station,input_gap_s=gap,
                        tick=int.from_bytes(bytes(t.read_memory_block8(sy['Systick_1ms'][0],8)),'little'),
                        gpio=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)],
                        output=list(t.read_memory_block8(sy['output'][0],8)),
                        AO=list(struct.unpack('<2H',bytes(t.read_memory_block8(sy['DA'][0],4)))),
                        settings=read_params(t,{k:v[0] for k,v in sy.items()},165,42),
                        published=read_params(t,{k:v[0] for k,v in sy.items()},1420,82),
                        requests=read_params(t,{k:v[0] for k,v in sy.items()},1400,14),
                        faults=read_params(t,{k:v[0] for k,v in sy.items()},600,28),
                        EEV=read_params(t,{k:v[0] for k,v in sy.items()},805,8),symbols={})
                    for name in ('PSC316DefrostState','PSC316DefrostStateTime','PSC316DefrostRecoveryTick',
                        'PSC316DefrostRecoveryTiming','PSC316DefrostRunTime','PSC316DefrostFirstStartAt',
                        'PSC316DefrostActiveTick','PSC316DefrostFirstStartTick','PSC316DefrostRunTick',
                        'PSC316DefrostRunMs','PSC316DefrostRunTiming',
                        'PSC316DefrostTimedMode','PSC316DefrostEligible','PSC316DefrostEnded','PSC316DefrostStarted',
                        'NormalEnvLowTick','NormalEnvLowTiming','FinLowTick','FinLowTiming','FinTemp',
                        'CompRunTime','CompStopTime','DefGapCount','NormalEnvLowCount','FinLowCount',
                        'TimerDefrostMode','EnableCheckLow','AmbientLockout','AmbientWaitActive','SensorStatus'):
                        if name not in sy:continue
                        a,n=sy[name];raw=bytes(t.read_memory_block8(a,n))
                        if name in ('PSC316DefrostRecoveryTick','PSC316DefrostActiveTick','PSC316DefrostFirstStartTick','NormalEnvLowTick'):v=int.from_bytes(raw,'little')
                        elif name=='FinTemp':v=list(struct.unpack('<'+'h'*(n//2),raw))
                        elif name in ('PSC316DefrostRunTick','FinLowTick'):v=list(struct.unpack('<QQ',raw))
                        elif n%4==0 and name not in ('SensorStatus',):v=list(struct.unpack('<'+'I'*(n//4),raw))
                        else:v=list(raw)
                        z['symbols'][name]=v
                    z['tick_after']=int.from_bytes(bytes(t.read_memory_block8(sy['Systick_1ms'][0],8)),'little')
                    stream.write(json.dumps(z,separators=(',',':'))+'\n');messages.put(('sample',z))
                    next_read=now+.12;gap=0
                stop.wait(.003)
    except BaseException:messages.put(('error',traceback.format_exc()))
    finally:
        if ss:ss.close()

b.worker=worker
class Bench(b.Bench):
    def run(self):
        self.setup()
        self.log['prior_attempt']='原目录保留第二轮翅片计时重置超时，改用更大温差的原始NTC模拟并加采FinTemp。固件不改。'
        self.log['scope']='Both316 stopped; rawNTC condition holds only; no defrost/start command, no counter/output writes'
        for trial in range(2):
            for u in self.workers:self.temp(u,{0:120,1:0,2:0})
            self.wait('trial'+str(trial)+' above-threshold resets',lambda z:all(
                v['symbols']['NormalEnvLowCount'][0]==0 and v['symbols']['FinLowCount'][:2]==[0,0]
                for v in self.last.values()),20)
            self.hold('above-threshold reset stable',2)
            self.mark('TRIAL'+str(trial)+' all holds zero')
            for u in self.workers:self.temp(u,{0:50,1:-100,2:-100})
            self.wait('trial'+str(trial)+' full30s fin condition',lambda z:all(
                v['symbols']['FinLowCount'][:2]==[30,30] for v in self.last.values()),40)
            self.mark('TRIAL'+str(trial)+' FIN30 full')
            self.wait('trial'+str(trial)+' full60s ambient condition',lambda z:all(
                v['symbols']['NormalEnvLowCount'][0]==60 for v in self.last.values()),40)
            self.mark('TRIAL'+str(trial)+' ENV60 full')
            assert all(not any(v['gpio'][i] for i in (0,1,2,3,4,5,7)) for v in self.last.values())
            assert self.rd(398)==self.rd(709)==0
            self.log['cases'].append(dict(trial=trial,ambient_s=60,fin_s=30,stopped=True));self.save()
        self.log['sequence_completed']=True;self.save()

def main():
    x=Bench()
    try:x.run()
    except BaseException:x.log['error']=traceback.format_exc();x.save();raise
    finally:x.finish()
    print('TWO BOARD CONDITION HOLD SEQUENCE COMPLETE',flush=True)

if __name__=='__main__':main()
