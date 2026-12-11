"""S07 current330 normal parameter save and debug-reset control; no flash.

Uses existing valid EEPROM records only; does not erase/corrupt slots to reproduce
the known one-invalid-slot case. Debug reset is explicitly not a power-cut test.
"""
import json,struct,time,traceback
from pathlib import Path
import deploy_production_v1064_v1246_20261118 as d
from diagnose_manual_do_20261126 import BOARDS
from test_defrost_lifecycle_arm import Firmware

ROOT=Path(__file__).resolve().parents[1];DAY=ROOT/'测试证据/安全问题在线验证_20261201'
IMAGE=ROOT/'.codex-tmp/defrost_clock_v1259_20261130/PRODUCTION/PSC330_V10.83_PRODUCTION.hex'

class Bench:
    def __init__(self):
        self.path=DAY/('S07_现有记录保存重启_'+str(time.time_ns())+'.json')
        self.q=dict(started=d.now(),scope=__doc__,steps=[],writes=[],restored=False)
        self.c=d.client();self.ss=d.ConnectHelper.session_with_chosen_probe(unique_id=BOARDS[0][1],target_override=BOARDS[0][2],options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000})
        self.ss.open();self.t=self.ss.target;self.sy=Firmware(IMAGE.with_suffix('.axf')).symbols
        self.q['verified_bytes']=d.verify(self.t,IMAGE)
        assert self.rd(398)==self.rd(709)==self.rd(1300)==0
        self.q['original_cfg']=self.rd(1229,60);self.original=self.rd(1237);self.save()
    def save(self):
        p=self.path.with_suffix('.tmp');p.write_text(json.dumps(self.q,ensure_ascii=False,indent=2),'utf8');p.replace(self.path)
    def rd(self,a,n=1):
        v=self.c.read_holding_registers(1,a,n);return v[0] if n==1 else v
    def var(self,name):
        a,n=self.sy[name];return list(self.t.read_memory_block8(a,n))
    def snap(self,label):
        main=list(struct.unpack('<500h',bytes(self.t.read_memory_block8(self.sy['Parameter'][0],1000))))
        old=list(struct.unpack('<500h',bytes(self.t.read_memory_block8(self.sy['Old_Parameter'][0],1000))))
        return dict(at=d.now(),t=time.monotonic(),label=label,cfg=self.rd(1229,60),request=self.rd(398),step=self.rd(709),gate=self.rd(1300),
                    tick_ms=int.from_bytes(bytes(self.var('Systick_1ms')),'little'),
                    main_saved_shadow_mismatches=[i for i in range(1,500) if main[i]!=old[i]],
                    flags={n:self.var(n) for n in ('IndoorAiCfgSeq','IndoorAiCfgActive','IndoorAiCfgLoaded','IndoorAiCfgDirty','IndoorAiStState','EEpflag','IndoorParameterSaveState') if n in self.sy},
                    shadow=list(struct.unpack('<60H',bytes(self.t.read_memory_block8(self.sy['IndoorAiCfgShadow'][0],120)))))
    def saved(self,label):
        end=time.monotonic()+190;lastprint=0;stable=None
        while True:
            z=self.snap(label);self.q['progress']=z;self.save()
            assert z['request']==z['step']==z['gate']==0
            ready=z['cfg']==z['shadow'] and not z['main_saved_shadow_mismatches'] and all(not any(z['flags'][n]) for n in ('IndoorAiCfgDirty','IndoorAiStState','EEpflag','IndoorParameterSaveState') if n in z['flags'])
            stable=(stable or time.monotonic()) if ready else None
            if stable and time.monotonic()-stable>2:break
            if time.monotonic()-lastprint>25:print('S07 waiting EEPROM',label,z['flags'],flush=True);lastprint=time.monotonic()
            assert time.monotonic()<end,('save wait timeout',z)
            time.sleep(.3)
        self.q['steps'].append(z);self.save();return z
    def write(self,value):
        e=dict(at=d.now(),address=1237,before=self.rd(1237),value=value&65535);self.q['writes'].append(e);self.save()
        self.c.write_single_register(1,1237,value&65535);assert self.rd(1237)==(value&65535)
    def reboot(self,label):
        self.q['steps'].append(dict(at=d.now(),action='ST-Link hardware reset',label=label,not_real_power_cut=True));self.save()
        self.t.reset();end=time.monotonic()+35
        while True:
            time.sleep(.4)
            try:
                flags={n:self.var(n) for n in ('IndoorAiCfgLoaded','IndoorAiCfgDirty','IndoorAiStState')}
                if any(flags['IndoorAiCfgLoaded']) and self.rd(2622,3)==[330,10,83]:break
            except Exception:pass
            assert time.monotonic()<end,'boot reload timeout'
        z=self.snap(label);self.q['steps'].append(z);self.save();return z
    def run(self):
        self.saved('original configuration settled before reset')
        for increment in (1,2):
            expected=(self.original+increment)&65535;self.write(expected);self.saved('marker'+str(increment)+' saved')
            z=self.reboot('marker'+str(increment)+' after debug reset')
            result=dict(at=d.now(),marker=increment,expected=expected,actual=z['cfg'][8],passed=z['cfg'][8]==expected,seq=z['flags']['IndoorAiCfgSeq'])
            self.q.setdefault('results',[]).append(result);self.save();print('S07 RESULT',result,flush=True)
        self.q['conditional_invalid_slot_test']='Not introduced into live EEPROM; existing valid-slot save/reset controls only. Offline reproduction remains unresolved.'
        self.q['sequence_completed']=True;self.save()
    def close(self):
        try:
            self.write(self.original);self.saved('original AI offset restored and saved')
            self.q['final']=self.snap('final');self.q['restored']=self.q['final']['cfg']==self.q['original_cfg'];assert self.q['restored']
        except BaseException:self.q['restore_error']=traceback.format_exc();raise
        finally:
            self.ss.close();self.c.close();self.q['finished']=d.now();self.save()

def main():
    b=Bench()
    try:b.run()
    except BaseException:b.q['error']=traceback.format_exc();b.save();raise
    finally:b.close()
    print('EVIDENCE',b.path,flush=True)

if __name__=='__main__':main()
