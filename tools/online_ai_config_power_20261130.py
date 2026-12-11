"""Stopped PRODUCTION AI configuration tests via COM6; SWD is read-only.

No firmware flash/reset, ADC/AI/fault/timer/output forcing. Real power cycle is
performed by the user only after prepare_power has saved and closed all links.
"""
import argparse,json,math,struct,time,traceback
from contextlib import ExitStack
from pathlib import Path
import deploy_production_v1064_v1246_20261118 as d
from build_defrost_clock_v1259_20261130 import OUT,inventory
from diagnose_manual_do_20261126 import BOARDS

R=Path(__file__).resolve().parents[1]
DAY=R/'测试证据/AI禁用量程偏移与断电保存_20261130'
DISPLAYS=[500,501,903,1125,519]

def signed(v):return v-65536 if v>=32768 else v
def dump(p,q):
    temp=p.with_suffix('.tmp');temp.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    for n in range(30):
        try:temp.replace(p);return
        except PermissionError:
            if n==29:raise
            time.sleep(.02)

class Bench:
    def __init__(self,action):
        self.action=action;self.stack=ExitStack();self.c=None;self.boards={};self.notice=0
        self.path=DAY/'在线检查.json';self.stream=(DAY/'在线原始采样.jsonl').open('a',encoding='utf8',buffering=1)
        original=json.loads((DAY/'只读预检及原参数备份.json').read_text('utf8'))
        if self.path.exists():self.q=json.loads(self.path.read_text('utf8'))
        else:
            self.q=dict(started=d.now(),scope='3305AI + actual316 stations1/2 each4AI; real raw ADC inputs kept; normalCOM6 settings only; SWD read only',
                source_inventory=inventory(),original=original,writes=[],checks=[],findings=[],actions=[])
        assert inventory()==self.q['source_inventory']
        self.q['actions'].append(dict(action=action,started=d.now()));self.save()
        self.c=d.client()
        for name,uid,target,_ in BOARDS:
            image=OUT/'PRODUCTION'/('PSC330_V10.83_PRODUCTION.hex' if name=='330' else 'PSC316_V12.59_PRODUCTION.hex')
            ss=self.stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,
                options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}))
            t=ss.target;sy=d.symbols(image.with_suffix('.axf'));verified=d.verify(t,image)
            u=0 if name=='330' else t.read16(sy['Parameter']+394)
            assert u in (0,1,2) and u not in self.boards
            self.boards[u]=dict(t=t,sy=sy,name=name,verified_bytes=verified)
        self.base={int(a)+i:v for a,values in original['all_parameters'].items() for i,v in enumerate(values)}
        self.base_cfg={0:[signed(v) for v in self.base_values(1229,60)]}
        for u in (1,2):self.base_cfg[u]=[signed(v) for v in self.base_values(2680+(u-1)*49,48)]
        self.sample('attach baseline')

    def save(self):dump(self.path,self.q)
    def base_values(self,a,n):return [self.base[a+i] for i in range(n)]
    def rd(self,a,n=1):return self.c.read_holding_registers(1,a,n)
    def p(self,u,a,n=1):
        b=self.boards[u]
        return list(struct.unpack('<'+'h'*n,bytes(b['t'].read_memory_block8(b['sy']['Parameter']+2*a,2*n))))
    def cfg(self,u,ch):return self.p(u,(1229 if u==0 else 302)+12*ch,12)
    def job_active(self):
        b=self.boards[0];return b['t'].read8(b['sy']['PSC316WriteJob'])
    def raw(self,u):
        b=self.boards[u];n=5 if u==0 else 4
        return list(struct.unpack('<'+'h'*n,bytes(b['t'].read_memory_block8(b['sy']['AI'],2*n))))

    def sample(self,label):
        z=dict(at=d.now(),t=time.monotonic(),label=label,boards={})
        for u,b in self.boards.items():
            t=b['t'];sy=b['sy'];raw0=self.raw(u)
            cfg=self.p(u,1229 if u==0 else 302,60 if u==0 else 48)
            displays=[self.p(0,a)[0] for a in DISPLAYS] if u==0 else [self.p(u,a)[0] for a in (1443,1445,1444,1446)]
            if u==0:
                output=list(t.read_memory_block8(sy['output'],16));ao=self.p(0,914,10)
                assert self.p(0,398)[0]==self.p(0,709)[0]==self.p(0,1300)[0]==0,('unexpected running/gate',label)
                assert not any(output[i] for i in (0,1,2,3,4,6,7,8,9,10,11,12,13,14,15)),('unexpected330 actuator',output)
            else:
                pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
                output=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)]
                ao=list(struct.unpack('<HH',bytes(t.read_memory_block8(sy['DA'],4))))
                assert not any(output[i] for i in (0,1,2,3,4,5,7)) and not any(ao),('unexpected outdoor actuator',u,output,ao)
            z['boards'][str(u)]=dict(raw_before=raw0,raw_after=self.raw(u),cfg=cfg,display=displays,
                secondary=self.p(0,1126)[0] if u==0 else None,
                sensor_status=list(t.read_memory_block8(sy['SensorStatus'],5 if u==0 else 4)),
                faults=self.p(u,594 if u==0 else 600,54 if u==0 else 28),output=output,AO=ao,
                press_mode=self.p(u,107)[0],type_fan=self.p(u,165,2),display_address_map=DISPLAYS if u==0 else [1443,1445,1444,1446],
                tick=int.from_bytes(bytes(t.read_memory_block8(sy['Systick_1ms'],8)),'little'))
        self.stream.write(json.dumps(z,separators=(',',':'))+'\n')
        if z['t']-self.notice>25:
            print('AI',label,z['at'],'raw',[v['raw_after'] for v in z['boards'].values()],flush=True)
            self.notice=z['t'];self.q['progress']=dict(at=z['at'],label=label);self.save()
        return z

    def write(self,a,v):
        v&=65535
        if self.rd(a)[0]==v:return
        e=dict(at=d.now(),address=a,value=signed(v),before=self.rd(a)[0]);self.q['writes'].append(e);self.save()
        self.c.write_single_register(1,a,v)
        end=time.monotonic()+45
        while self.rd(a)[0]!=v:
            assert time.monotonic()<end,('write mirror timeout',a,v)
            time.sleep(.1)
        e['readback']=self.rd(a)[0];e['finished']=d.now();self.save()

    def set_cfg(self,u,ch,values):
        assert len(values)==12
        if u==0:
            a=1229+12*ch
            if self.cfg(u,ch)==values:return
            e=dict(at=d.now(),unit=0,channel=ch,address=a,values=values);self.q['writes'].append(e);self.save()
            self.c.write_multiple_registers(1,a,[v&65535 for v in values])
            assert self.cfg(u,ch)==values,('indoor block write failed',ch,values,self.cfg(u,ch))
            e['verified']=True;self.save();return
        for i,v in enumerate(values):
            if self.cfg(u,ch)[i]==v:continue
            a=2680+(u-1)*49+12*ch+i;target=302+12*ch+i
            e=dict(at=d.now(),unit=u,channel=ch,address=a,target_address=target,value=v,before=self.p(u,target)[0]);self.q['writes'].append(e);self.save()
            end=time.monotonic()+35
            while self.job_active():
                assert time.monotonic()<end,'gateway slot stuck'
                time.sleep(.05)
            for attempt in range(3):
                try:self.c.write_single_register(1,a,v&65535);break
                except Exception as ex:
                    e.setdefault('ack_errors',[]).append(str(ex));self.save()
                    if self.p(u,target)[0]==v:break
                    if attempt==2:raise
                    time.sleep(.4)
            while not(self.p(u,target)[0]==v and not self.job_active()):
                assert time.monotonic()<end,('gateway verify timeout',u,a,v,self.p(u,target),self.rd(a),self.p(0,1830+(u-1)*48+42,3))
                time.sleep(.05)
            e.update(verified=True,finished=d.now());self.save()
        assert self.cfg(u,ch)==values
        # Each word already passed the316 write/readback job. Wait for the full
        # calibration mirror once per group rather than once per word.
        a=2680+(u-1)*49+12*ch;end=time.monotonic()+35
        while [signed(v) for v in self.rd(a,12)]!=values:
            assert time.monotonic()<end,('group mirror timeout',u,ch,values,self.rd(a,12))
            time.sleep(.1)
        self.q.setdefault('group_readbacks',[]).append(dict(at=d.now(),unit=u,channel=ch,values=values,mirror_verified=True));self.save()

    @staticmethod
    def expected(raw,cfg,u,secondary=False):
        if not cfg[0] or (cfg[9]>0 and raw<cfg[9]*(10 if u==0 else 1)):return 0 if u==0 else 9999
        low,high=cfg[2]*(10 if u==0 else 1),cfg[3]*(10 if u==0 else 1)
        el,eh=cfg[6:8] if secondary else cfg[4:6]
        if low==high:return el+cfg[8] if u==0 else 9999
        value=math.trunc((raw-low)*(eh-el)/(high-low))+el+cfg[8]
        return max(min(el,eh),min(max(el,eh),value))

    def conversion(self,u,ch,label,seconds=.5):
        deadline=time.monotonic()+12;stable=None;last=None
        while True:
            z=self.sample(label);b=z['boards'][str(u)];cfg=b['cfg'][12*ch:12*ch+12]
            raw=[b['raw_before'][ch],b['raw_after'][ch]]
            exp=[self.expected(r,cfg,u) for r in raw]
            good=min(exp)-3<=b['display'][ch]<=max(exp)+3 and b['sensor_status'][ch]==0
            if u and ch<2 and b['press_mode']!=1:good=False
            exp2=[]
            if u==0 and ch==3:
                exp2=[self.expected(r,cfg,u,True) for r in raw]
                good=good and min(exp2)-3<=b['secondary']<=max(exp2)+3
            if good:
                stable=stable or time.monotonic()
                if time.monotonic()-stable>=seconds:
                    r=dict(name=label,unit=u,channel=ch,passed=True,expected_bounds=exp,expected_secondary=exp2,last=z)
                    self.q['checks'].append(r);self.save();return z
            else:stable=None;last=z
            assert time.monotonic()<deadline,('conversion mismatch',u,ch,label,exp,last)
            time.sleep(.1)

    def hold(self,label,seconds):
        end=time.monotonic()+seconds
        while time.monotonic()<end:self.sample(label);time.sleep(.12)

    def reset_faults(self):
        self.write(524,0 if self.rd(524)[0] else 1)
        self.hold('normal HMI full11s reset transmission window',12)
        end=time.monotonic()+20
        while any(any(self.p(u,606,6)) for u in (1,2)):
            self.sample('waiting actual outdoor reset feedback')
            assert time.monotonic()<end,'pressure fault did not clear after valid inputs restored'
            time.sleep(.15)

    def close(self):
        self.q['actions'][-1]['finished']=d.now();self.save()
        self.stack.close()
        if self.c:self.c.close()
        self.stream.close()

    def restore(self):
        self.write(398,0)
        # Valid positive engineering results before restoring installed type.
        for u in (0,1,2):
            for ch in range(5 if u==0 else 4):self.set_cfg(u,ch,self.base_cfg[u][12*ch:12*ch+12])
        for a in (1343,1344,163,164,1388):self.write(a,self.base[a])
        self.reset_faults()
        self.q['restored_configuration']=self.sample('all original AI/configuration restored');self.save()

    def matrix(self):
        assert not self.q.get('matrix_completed')
        completed={(v['unit'],v['channel']) for v in self.q['checks'] if v.get('passed') and v['name'].endswith(' restored original')}
        self.q.setdefault('runner_revisions',[]).append(dict(at=d.now(),reason='Correct316 channel display order1443/1445/1444/1446; full11s reset window; individual target readback and group mirror confirmation',skip_completed=sorted(completed)));self.save()
        self.write(398,0)
        for a in (163,164,1388):self.write(a,0)
        self.write(1343,1);self.write(1344,2)
        end=time.monotonic()+60
        while not all(self.p(u,165,2)==[1,2] and self.p(u,107)==[1] for u in (1,2)):
            assert time.monotonic()<end,'typeII needed to exercise high-pressure AI'
            time.sleep(.2)
        self.reset_faults()
        for u in (0,1,2):
            for ch in range(5 if u==0 else 4):
                if (u,ch) in completed:continue
                tag=f'unit{u}/AI{ch}'
                original=self.base_cfg[u][12*ch:12*ch+12]
                cfg=original.copy();cfg[0]=1;cfg[2:6]=[0,100 if u==0 else 2000,100,1100]
                cfg[8]=0;cfg[9]=0
                if u==0 and ch==3:cfg[6:8]=[20,220]
                self.set_cfg(u,ch,cfg);self.conversion(u,ch,tag+' base linear')
                cfg[0]=0;before=self.sample(tag+' before disable')
                self.set_cfg(u,ch,cfg);self.conversion(u,ch,tag+' disabled output invalid/zero')
                self.hold(tag+' disabled alarm observation',3.5)
                after=self.sample(tag+' disabled final')
                if u and ch<2:
                    old=before['boards'][str(u)]['faults'][6+ch]
                    new=after['boards'][str(u)]['faults'][6+ch]
                    item=dict(name=tag+' disable must not fabricate HP alarm',passed=not(new and not old),
                        unit=u,channel=ch,before=old,after=new,raw_sensor_status=after['boards'][str(u)]['sensor_status'][ch],
                        engineering=after['boards'][str(u)]['display'][ch])
                    self.q['checks'].append(item)
                    if not item['passed']:self.q['findings'].append(item);print('FINDING',item,flush=True)
                    self.save()
                cfg[0]=1;self.set_cfg(u,ch,cfg);self.conversion(u,ch,tag+' reenabled original slope')
                if u and ch<2:self.reset_faults()
                for name,sl,sh,el,eh,offset in (
                    ('asymmetric signal span',10 if u==0 else 200,60 if u==0 else 1200,100,1100,0),
                    ('below signal range clamp',60 if u==0 else 1200,100 if u==0 else 2000,100,1100,0),
                    ('above signal range clamp',0,40 if u==0 else 800,100,1100,0),
                    ('negative engineering low',0,100 if u==0 else 2000,-200,1800,0),
                    ('positive offset37',0,100 if u==0 else 2000,100,1100,37),
                    ('negative offset41',0,100 if u==0 else 2000,100,1100,-41)):
                    cfg[2:6]=[sl,sh,el,eh];cfg[8]=offset
                    self.set_cfg(u,ch,cfg);self.conversion(u,ch,tag+' '+name)
                self.set_cfg(u,ch,original)
                self.conversion(u,ch,tag+' restored original')
                print('CHANNEL COMPLETE',tag,'findings',len(self.q['findings']),flush=True)
        self.q['matrix_completed']=True;self.q['matrix_finished']=d.now();self.save()
        self.restore();self.saved('matrix original restoration')

    def saved(self,label):
        end=time.monotonic()+180;stable=None
        while True:
            rows=[];good=True
            for u,b in self.boards.items():
                t=b['t'];sy=b['sy'];a,n=(1229,60) if u==0 else (302,48)
                values=self.p(u,a,n)
                shadow_addr=sy['IndoorAiCfgShadow'] if u==0 else sy['Old_Parameter']+2*a
                shadow=list(struct.unpack('<'+'h'*n,bytes(t.read_memory_block8(shadow_addr,2*n))))
                flags={k:t.read8(sy[k]) for k in ('EEpflag','IndoorAiCfgDirty','IndoorAiStState','IndoorParameterSaveState') if k in sy}
                errors={k:t.read16(sy[k]) for k in ('CPURomWriteError','eepromerr') if k in sy}
                bad=[i for i,(v,s) in enumerate(zip(values,shadow)) if v!=s]
                rows.append(dict(unit=u,flags=flags,errors=errors,mismatches=bad))
                good=good and not bad and not any(flags.values()) and not any(errors.values())
            self.q['save_progress']=dict(label=label,at=d.now(),boards=rows);self.save()
            if good:
                stable=stable or time.monotonic()
                if time.monotonic()-stable>=2:break
            else:stable=None
            self.sample(label+' EEPROM wait')
            assert time.monotonic()<end,('save not ready',rows)
            time.sleep(.2)
        self.q.setdefault('save_checks',[]).append(dict(label=label,at=d.now(),passed=True,boards=rows));self.save()

    def prepare_power(self):
        assert self.q.get('matrix_completed') and not self.q.get('power_ready')
        self.write(398,0)
        for a in (163,164,1388):self.write(a,0)
        # Keep typeI during the all-disabled persistence record; it has no HP AI.
        self.write(1343,0);self.write(1344,1)
        self.hold('typeI restored before power record',3)
        target={}
        for u in (0,1,2):
            target[str(u)]=[]
            for ch in range(5 if u==0 else 4):
                cfg=self.base_cfg[u][12*ch:12*ch+12].copy();cfg[0]=0
                cfg[2:6]=[7+ch,83+ch,100+11*ch,1100+21*ch] if u==0 else [200+30*ch+20*u,1800-20*ch,50+17*ch+10*u,1300+20*ch+10*u]
                cfg[8]=31+ch if ch%2==0 else -33-ch;cfg[9]=0
                if u==0 and ch==3:cfg[6:8]=[21,231]
                self.set_cfg(u,ch,cfg);target[str(u)].extend(cfg)
        self.q['power_target']=target;self.save()
        self.reset_faults();self.saved('test marker values before real power cut')
        self.q['power_before']=self.sample('POWER READY stopped, all test values saved')
        self.q['power_ready']=True;self.q['power_ready_at']=d.now();self.save()
        dump(DAY/'断电前期望参数.json',dict(at=d.now(),values=target,control={'398':0,'163':0,'164':0,'1388':0},source_inventory=inventory()))
        print('POWER READY: all links will close; ask user for real330+two316 power cut',flush=True)

    def after_power(self):
        assert self.q.get('power_ready') and not self.q.get('power_checked')
        assert (DAY/'用户实际断电确认.json').exists(),'real power cut confirmation required; no reset substitute'
        end=time.monotonic()+90
        while True:
            mismatch={}
            for u in (0,1,2):
                actual=self.p(u,1229 if u==0 else 302,60 if u==0 else 48)
                wanted=self.q['power_target'][str(u)]
                bad={str(i):[w,v] for i,(w,v) in enumerate(zip(wanted,actual)) if w!=v}
                if bad:mismatch[str(u)]=bad
                hmi=[signed(v) for v in self.rd(1229 if u==0 else 2680+(u-1)*49,60 if u==0 else 48)]
                bad_hmi={str(i):[w,v] for i,(w,v) in enumerate(zip(wanted,hmi)) if w!=v}
                if bad_hmi:mismatch[str(u)+'_HMI']=bad_hmi
            self.q['power_readback_mismatches']=mismatch;self.save()
            if not mismatch:break
            assert time.monotonic()<end,('power retention mismatch',mismatch)
            time.sleep(.5)
        z=self.sample('real power-up readback before any restore')
        self.q['power_after']=z
        self.q['boot_clock_check']={str(u):dict(before=self.q['power_before']['boards'][str(u)]['tick'],
            after=z['boards'][str(u)]['tick'],restarted=z['boards'][str(u)]['tick']<self.q['power_before']['boards'][str(u)]['tick']) for u in (0,1,2)}
        self.save();assert all(v['restarted'] for v in self.q['boot_clock_check'].values()),'not all three boards rebooted; retain this as an incomplete actual power cycle'
        self.q['power_checked']=True;self.q['power_checked_at']=d.now();self.save()
        for u in (0,1,2):
            for ch in range(5 if u==0 else 4):
                cfg=self.cfg(u,ch);cfg[0]=1;self.set_cfg(u,ch,cfg)
        self.write(1343,1);self.write(1344,2);self.hold('postboot typeII and enabled marker settle',3)
        self.reset_faults()
        for u in (0,1,2):
            for ch in range(5 if u==0 else 4):self.conversion(u,ch,f'postboot unit{u}/AI{ch} retained engineering conversion')
        self.restore();self.saved('original configuration restored after power test')
        for u in (0,1,2):
            assert self.p(u,1229 if u==0 else 302,60 if u==0 else 48)==self.base_cfg[u]
        self.q['final']=self.sample('FINAL original settings and inputs; stopped')
        self.q['restored']=True;self.q['finished']=d.now();self.save()
        print('POWER RETENTION AND ORIGINAL RESTORATION COMPLETE',flush=True)

def main():
    ap=argparse.ArgumentParser();ap.add_argument('action',choices=['matrix','prepare_power','after_power','restore']);a=ap.parse_args()
    b=None
    try:
        b=Bench(a.action);getattr(b,a.action)()
    except BaseException:
        if b:
            b.q.setdefault('errors',[]).append(dict(at=d.now(),action=a.action,error=traceback.format_exc()));b.save()
            try:b.restore();b.saved('failure cleanup original configuration')
            except BaseException:b.q['cleanup_error']=traceback.format_exc();b.save()
        raise
    finally:
        if b:b.close()

if __name__=='__main__':main()
