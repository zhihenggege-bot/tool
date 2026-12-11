"""Execute actual V10.80 ARM transport with CRC replies and timed RTU loss."""
import json
import traceback
from test_defrost_lifecycle_arm import Firmware
from build_factory_fix_v1080_20261126 import OUT, OLD, DAY
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_LR, UC_ARM_REG_R0

checks=[]
def ck(name,a,b=True):
    checks.append(dict(name=name,passed=a==b,actual=a,expected=b));assert a==b,checks[-1]

class Bus:
    def __init__(self,live=(3,4),old=False,firmware_path=None):
        self.f=f=Firmware(firmware_path or ((OLD/'PSC330_V10.79_PRODUCTION.axf') if old else (OUT/'PRODUCTION/PSC330_V10.80_PRODUCTION.axf')))
        f.uc.mem_map(0x22000000,0x100000);f.call('ParameterInit')
        for i in range(500):f.p(i,f.var('Parameter_def',index=i,width=2))
        f.p(214,5);f.p(388,4);f.p(709,0);f.var('BoardAddressSet',0);f.var('Systick_1ms',20000)
        self.now=20000;self.sent=[];self.live=set(live);self.gates={u:0 for u in range(1,5)};self.pending=None
        self.words={u:0x00ff for u in range(1,5)}
        self.stub={f.symbols[n][0]&~1 for n in ['UART5Init']+[f'StartUart{p}SendData' for p in (1,2,3,4,6)]}
        def hook(uc,a,size,data):
            if a in self.stub:
                uc.reg_write(UC_ARM_REG_R0,0);uc.reg_write(UC_ARM_REG_PC,uc.reg_read(UC_ARM_REG_LR))
            elif a==f.symbols['StartUart5SendData'][0]&~1:
                raw=bytes(uc.mem_read(f.symbols['ucUart5Buff'][0],f.var('ucUart5SendLen',width=2)))
                self.sent.append((self.now,raw))
                if raw[0] in self.live and raw[1] in (3,6,16):self.pending=raw
                # Run the real context registrar, replacing peripheral TX only.
                uc.reg_write(UC_ARM_REG_PC,f.symbols['PSC316Gateway_NoteTransmit'][0])
        f.uc.hook_add(UC_HOOK_CODE,hook)
    def advance(self,n):
        self.now+=n;self.f.var('Systick_1ms',self.now)
    def receive(self,data,valid_crc=True):
        f=self.f;a=f.symbols['ucUart5Buff'][0];f.uc.mem_write(a,data+b'\0\0')
        crc=f.call('CreatCRC',a,len(data));crc=crc if valid_crc else crc^1
        f.uc.mem_write(a+len(data),crc.to_bytes(2,'big'));f.var('ucUart5ReceLen',len(data)+2,width=2)
        f.call('ModuleReciData');self.advance(8);f.call('ModuleReciData')
    def reply(self,raw):
        u,fn=raw[:2];a=int.from_bytes(raw[2:4],'big');n=int.from_bytes(raw[4:6],'big')
        if fn==16:
            vals=[int.from_bytes(raw[7+i*2:9+i*2],'big') for i in range(n)]
            if a==1300:
                self.gates[u]=vals[0];self.words[u]=0xff+sum(v<<(8+i) for i,v in enumerate(vals[2:10]))
            self.receive(raw[:6])
        elif fn==6:self.receive(raw[:6])
        else:
            vals=[0]*n
            if a==1300:vals[0]=self.gates[u]
            if a==1470:vals[0]=self.words[u]
            if a==1460 and n>=11:vals[10]=self.words[u]
            if a==165:vals=[0,1]+[0]*(n-2)
            self.receive(bytes([u,3,n*2])+b''.join(v.to_bytes(2,'big') for v in vals))
    def step(self):
        self.f.call('ModuleSendData')
        if self.pending:
            raw=self.pending;self.pending=None;self.advance(50);self.reply(raw)
        self.advance(50)
        self.f.call('PLCset');self.f.call('PSC316Gateway_PublishToHMI')
    def run(self,ms):
        end=self.now+ms
        while self.now<end:self.step()
    def write(self,port,fn,a,value):
        f=self.f;raw=bytes([1,fn,a>>8,a&255])
        raw+=value.to_bytes(2,'big') if fn==6 else bytes([0,1,2])+value.to_bytes(2,'big')
        raw+=b'\0\0';f.uc.mem_write(f.symbols[f'ucUart{port}Buff'][0],raw)
        f.var(f'ucUart{port}ReceLen',len(raw),width=2);f.call(f'ModbusUart{port}Fun{fn}')
    def gate(self,v):self.write(1,6,1300,v)

def main():
    q=dict(passed=False,hardware_access=False,checks=checks)
    try:
        b=Bus();f=b.f;ck('Parameter length2912',f.symbols['Parameter'][1],5824)
        for a in range(2908,2912):ck(f'IOvalid{a}readonly',f.call('ParamCanWriteFromHMI',a,1),0)
        # Fast 0/1 before any serial scheduling, all six HMI ports and FC06/FC16.
        for port in range(1,7):
            for fn in (6,16):
                b.gate(1);b.run(5000)
                b.write(port,fn,1300,0);generation=f.var('FIOGeneration');b.write(port,fn,1300,1)
                ck(f'port{port}/FC{fn} hiddenzero latched',[f.var('FIOReleaseNeeded',index=i,width=1) for i in range(4)],[1]*4)
                ck(f'port{port}/FC{fn} one cannot discard generation',f.var('FIOGeneration'),generation)
                b.run(3000)
                ck(f'port{port}/FC{fn} online3/4 both exitconfirmed',[f.var('FIOReleaseNeeded',index=i,width=1) for i in (2,3)],[0,0])
        scenarios=[]
        for live in ((1,2,3,4),(3,4),(4,)):
            b=Bus(live);b.gate(1)
            for i,base in enumerate((1302,1310,2892,2900),1):b.f.p(base+4,1)
            b.run(55000);steady=[(t,r) for t,r in b.sent if t>30000]
            for u in live:
                writes=[(t,r) for t,r in steady if r[0]==u and r[1]==16 and int.from_bytes(r[2:4],'big')==1300 and r[7:9]==b'\0\1']
                ck(f'live{live} unit{u} correct DO routing',all(int.from_bytes(r[19:21],'big')==1 for t,r in writes) and len(writes)>8)
                arrivals=[t for t,r in steady if r[0]==u]
                gap=max(y-x for x,y in zip(arrivals,arrivals[1:]));ck(f'live{live} unit{u} gap below3s',gap<3000)
                scenarios.append(dict(live=live,unit=u,max_gap_ms=gap))
                ck(f'live{live} unit{u} IOvalid',b.f.p(2907+u),1)
                ck(f'live{live} unit{u} mirror',b.f.p(1600+70*(u-1)),0x10ff)
            # Correct shutdown does not remain owner forever because units are missing.
            b.gate(0);b.run(3000);ck(f'live{live} normal scheduler released',b.f.var('FIOOwned'),0)
            ck(f'live{live} online all gate0',all(b.gates[u]==0 for u in live))
            if 1 not in live:
                ck('offline exit remains latched',b.f.var('FIOReleaseNeeded',index=0,width=1),1)
                b.live.add(1);b.run(25000)
                ck('returning offline station exits then relinquishes',b.f.var('FIOReleaseNeeded',index=0,width=1),0)
                ck('returning offline station normal owner restored',b.f.var('FIOOwned'),0)
        q['scheduler']=scenarios
        # Skipping costly absent-unit polls must still raise genuine commfaults.
        b=Bus();b.gate(1);b.run(14000);b.live.remove(3);b.run(18000)
        ck('real response loss still marks unit3 offline, unit4 healthy',[b.f.var('UnitCommErr',index=u,width=2) for u in (3,4)],[1,0])
        ck('lostunit IO invalid, healthyunit IO valid',[b.f.p(2910),b.f.p(2911)],[0,1])
        b.live.add(3);b.run(14000)
        ck('returnedunit communication clears fault',[b.f.var('UnitCommErr',index=u,width=2) for u in (3,4)],[0,0])
        # A previous in-flight zero ACK must not confirm the next generation.
        b=Bus();b.gate(1);f=b.f;b.live.clear()
        f.var('PSC316UnitLastRespTick',b.now,2,8);b.step()
        raw=b.sent[-1][1];ck('zero first',raw[7:9].hex(),'0000')
        b.gate(0);b.gate(1);b.receive(raw[:6])
        ck('stale-generation ACK ignored',f.var('FIOReleaseAck',index=raw[0]-1,width=1),0)
        # Matching transaction context and CRC, zero readback, then fresh IO only.
        b=Bus();b.gate(1);f=b.f;b.live.clear();f.var('PSC316UnitLastRespTick',b.now,2,8);b.step();raw=b.sent[-1][1];u=raw[0]
        b.receive(bytes([4 if u==3 else 3])+raw[1:6]);ck('wrongunit ACK cannot confirm exit',f.var('FIOReleaseAck',index=u-1,width=1),0)
        b.receive(raw[:6],False);ck('badCRC cannot confirm exit',f.var('FIOReleaseAck',index=u-1,width=1),0)
        b.receive(raw[:6]);ck('matchingzero ACK accepted',f.var('FIOReleaseAck',index=u-1,width=1),1)
        b.step();ck('zero ACK followedby gate read',b.sent[-1][1][1:6].hex(),'0305140001')
        b.receive(bytes([u,3,2,0,1]));ck('nonzero readback cannot release',f.var('FIOReleaseNeeded',index=u-1,width=1),1)
        # Reconnect ACK cannot validate IO that was invalidated while offline.
        f.call('PSC316InvalidateIO',u);f.call('PSC316Gateway_NoteResponse',u);f.call('PSC316Gateway_PublishToHMI')
        ck('heartbeat alone cannot validate staleIO',f.p(2907+u),0)
        # Automatic traffic is byte-identical at1300=0 from clean startup.
        for count in (2,4):
            a=Bus(old=True);z=Bus()
            for x in (a,z):x.f.p(214,count+1);x.f.p(388,count);x.run(35000)
            ck(f'normal{count}unit exact timed bus unchanged',[(t,r.hex()) for t,r in z.sent],[(t,r.hex()) for t,r in a.sent])
        b=Bus();f=b.f;f.p(1300,1)
        for a in list(range(1302,1318))+list(range(2892,2908)):f.p(a,1)
        f.var('uc1s',1)
        for i in range(299):f.call('HandDebugY02Ctrl')
        ck('299s stillenabled',f.p(1300),1);f.call('HandDebugY02Ctrl')
        ck('300s clears gate all32 commands',[f.p(a) for a in list(range(1300,1319))+list(range(2892,2908))],[0]*35)
        q['passed']=True
    except BaseException:q['error']=traceback.format_exc();raise
    finally:(DAY/'ARM_regression.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print('V10.80 ACTUAL ARM PASS',len(checks),flush=True)

if __name__=='__main__':main()
