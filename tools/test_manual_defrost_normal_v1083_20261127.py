"""Run actual ARM normal RTU scheduler with missing/returning peers and CRC."""
import json
import traceback
from itertools import combinations
from test_factory_fix_v1080_20261126 import Bus as BaseBus
from build_normal_poll_v1082_20261126 import DAY as PREVIOUS_DAY
from build_manual_defrost_v1083_20261127 import OUT,OLD,DAY

checks=[]
def ck(name,actual,expected=True):
    checks.append(dict(name=name,actual=actual,expected=expected,passed=actual==expected))
    assert actual==expected,checks[-1]

class Bus(BaseBus):
    def __init__(self,live=(3,4),old=False,delay=50):
        super().__init__(live=live,firmware_path=(OLD/'PSC330_V10.81_PRODUCTION.axf') if old else (OUT/'PRODUCTION/PSC330_V10.83_PRODUCTION.axf'))
        self.delay=delay;self.history=[];self.registers={u:{} for u in range(1,5)}
        self.f.p(1300,0);self.f.p(709,2)
        self.f.p(42,120);self.f.p(304,0)
    def reply(self,raw):
        u,fn=raw[:2];a=int.from_bytes(raw[2:4],'big');n=int.from_bytes(raw[4:6],'big')
        if u in self.registers and fn==6:self.registers[u][a]=int.from_bytes(raw[4:6],'big')
        if fn==3 and a==1000:
            vals=([316,12,58,2026,11,26]+[0]*n)[:n]
            self.receive(bytes([u,3,n*2])+b''.join(v.to_bytes(2,'big') for v in vals))
        elif fn==3 and a==165:
            vals=[self.registers[u].get(a+i,1 if i==1 else 0) for i in range(n)]
            self.receive(bytes([u,3,n*2])+b''.join(v.to_bytes(2,'big') for v in vals))
        elif fn==3 and a in self.registers.get(u,{}):
            self.receive(bytes([u,3,2])+self.registers[u][a].to_bytes(2,'big'))
        elif fn==3 and a==1298:self.receive(bytes([u,3,2,1,44]))
        elif fn==3 and a==207:self.receive(bytes([u,3,2,0,10]))
        else:super().reply(raw)
    def step(self):
        f=self.f;f.call('ModuleSendData')
        if self.pending:
            raw=self.pending;self.pending=None;self.advance(self.delay);self.reply(raw)
        self.advance(70)
        f.call('CompMinRunStopCount');f.call('PLCset');f.call('PSC316Gateway_PublishToHMI')
        self.history.append(dict(t=self.now,comm=[f.var('UnitCommErr',index=u,width=2) for u in range(1,5)],
            stop=[f.var('CompMinStopCount',index=i,width=4) for i in range(2,10)],
            settings=[f.call('PSC316UnitSettingsReady',u) for u in range(1,5)]))

def summary(b,u,start):
    a=[(t,r) for t,r in b.sent if t>start and r[0]==u]
    def gap(addr=None):
        ts=[t for t,r in a if addr is None or (r[1]==3 and int.from_bytes(r[2:4],'big')==addr)]
        return max([y-x for x,y in zip(ts,ts[1:])]+[b.now-ts[-1] if ts else b.now-start])
    return dict(response_gap=gap(),status_gap=gap(1420),ambient_gap=gap(1298),wait_gap=gap(207),
                minstop=b.f.var('CompMinStopCount',index=2*u,width=4),settings=b.f.call('PSC316UnitSettingsReady',u))

def main():
    q=dict(passed=False,hardware=False,checks=checks,scenarios=[])
    try:
        # Same conditions as the captured failure; old version must reproduce it.
        history=json.loads((PREVIOUS_DAY/'ARM_old_failure.json').read_text('utf8'))
        ck('retained V10.81 count4/live3,4 actualARM reproduces false offline',any(h['comm'][2] or h['comm'][3] for h in history if h['t']>40000))
        ck('retained V10.81 minstop repeatedly fails to reach120',max(h['stop'][4] for h in history)<120)
        # Every connected subset, plus slow replies, with real120s observation.
        subsets=[c for n in range(1,5) for c in combinations(range(1,5),n)]
        for live,delay in [((3,4),180),((1,2,3,4),180)]+[(s,50) for s in subsets]:
            duration=160000 if live in ((3,4),(1,2,3,4)) else 45000
            b=Bus(live=live,delay=delay);b.run(duration)
            steady=[h for h in b.history if h['t']>35000]
            for u in live:
                s=summary(b,u,35000);q['scenarios'].append(dict(live=live,delay=delay,unit=u,**s))
                ck(f'{live}/{delay}ms unit{u}: no false commfault',any(h['comm'][u-1] for h in steady),False)
                ck(f'{live}/{delay}ms unit{u}: settings ready',s['settings'],1)
                ck(f'{live}/{delay}ms unit{u}: stop observation continuous',s['minstop']>=duration//1000-3)
                ck(f'{live}/{delay}ms unit{u}: response gap below3s',s['response_gap']<3000)
                ck(f'{live}/{delay}ms unit{u}: actual status continues within5s',s['status_gap']<5000)
                ck(f'{live}/{delay}ms unit{u}: ambient/wait readbacks stay under10s',max(s['ambient_gap'],s['wait_gap'])<10000)
            missing=set(range(1,5))-set(live)
            for u in missing:
                ts=[t for t,r in b.sent if t>40000 and r[0]==u]
                ck(f'{live}/{delay}ms missing{u}: probes backedoff5s',all(y-x>=5000 for x,y in zip(ts,ts[1:])))
            ck(f'{live}/{delay}ms shared broadcasts keep advancing',any(r[0]==254 and int.from_bytes(r[2:4],'big')==198 for t,r in b.sent))
            print('PASS NORMAL',live,delay,flush=True)
        # A true disconnection must still invalidate settings and stop timer.
        b=Bus();b.run(20000);b.live.remove(3);lost=b.now;b.run(8000)
        ck('true loss3 detected',[b.f.var('UnitCommErr',index=u,width=2) for u in (3,4)],[1,0])
        ck('true loss3 minstop clears',b.f.var('CompMinStopCount',index=6,width=4),0)
        ck('true loss3 settings unready',b.f.call('PSC316UnitSettingsReady',3),0)
        ck('healthy4 timer continues',b.f.var('CompMinStopCount',index=8,width=4)>=25)
        b.live.add(3);returned=b.now;b.run(12000)
        ck('return3 automatically reacquired',[b.f.var('UnitCommErr',index=u,width=2) for u in (3,4)],[0,0])
        ck('return3 settings refreshed',b.f.call('PSC316UnitSettingsReady',3),1)
        ck('return3 does not bypass120s',b.f.var('CompMinStopCount',index=6,width=4)<120)
        for u,addr in ((3,1930),(4,1978)):
            b.f.p(709,0);b.f.p(addr,0)
            b.write(1,6,addr,1);queued=b.now;b.run(5500)
            ck(f'HMI unit{u} write/readback continues underpriority',b.f.var('PSC316WriteState',index=u-1,width=1),2)
            ck(f'HMI unit{u} peer actually gotsetting',b.registers[u].get(169),1)
        # Normal gate keeps all manual commands inaccessible at runtime.
        for port in range(1,7):
            for fn in (6,16):
                for addr in (1302,1310,2892,2900):
                    b.f.p(addr,0);b.write(port,fn,addr,1)
                    ck(f'normal DO guard port{port} fn{fn} addr{addr}',b.f.p(addr),0)
        # Factory scheduler itself must still meet its unchanged lease/reentry.
        b=Bus();b.f.p(709,0);b.gate(1);b.run(12000)
        for u in (3,4):
            ck(f'factory unit{u} remains online',b.f.var('UnitCommErr',index=u,width=2),0)
            ck(f'factory unit{u} gate asserted',b.gates[u],1)
        b.gate(0);b.gate(1);b.run(5000)
        ck('factory rapid0/1 releases3,4 before reentry',[b.f.var('FIOReleaseNeeded',index=i,width=1) for i in (2,3)],[0,0])
        b.gate(0);b.run(8000);ck('factory exit returns normal owner',b.f.var('FIOOwned'),0)
        ck('factory exit real units gate0',[b.gates[u] for u in (3,4)],[0,0])
        # Enabled extension21 still polled and protected, absent21 does not starve peers.
        b=Bus(live=(1,2));b.f.p(388,2);b.f.p(214,3);b.f.p(304,1);b.run(70000)
        ck('real enabled missing21 protection retained',b.f.p(610),1)
        ck('21 failure does not corrupt healthy peers',[b.f.var('UnitCommErr',index=u,width=2) for u in (1,2)],[0,0])
        for count in (1,2,3):
            b=Bus(live=tuple(range(1,count+1)));b.f.p(388,count);b.f.p(214,count+1);b.run(30000)
            ck(f'count{count} shared broadcast not mistaken forofflineunit',any(r[0]==254 and int.from_bytes(r[2:4],'big')==198 for t,r in b.sent))
        q['passed']=True
    except BaseException:q['error']=traceback.format_exc();raise
    finally:(DAY/'ARM_normal_regression.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print('V10.83 NORMAL ARM PASS',len(checks),flush=True)

if __name__=='__main__':main()
