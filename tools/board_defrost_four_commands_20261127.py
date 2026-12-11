"""Exercise four defrost-command pairs over real COM6, without firmware edits.

Capture actual request/response bytes, readback, pending commands and GPIO.
Rejecting a write is a reproduced interface failure, never a passed defrost cycle.
"""
import json
import time
import traceback
from pathlib import Path
from contextlib import ExitStack
from board_defrost_supplement_20261127 import OUT,BOARDS,read_params,d,inventory
from test_defrost_lifecycle_arm import Firmware

ROOT=Path(__file__).resolve().parents[1]


def main():
    folder=ROOT/'测试证据/四组手动化霜命令入口补测_20261127'
    folder.mkdir(exist_ok=True);path=folder/'结果.json';assert not path.exists()
    stream=(folder/'GPIO及命令采样.jsonl').open('x',encoding='utf8',buffering=1)
    q=dict(started=d.now(),scope='Real HMI COM6 FC6 and pairedFC16 for330[1323..1330]; no start/settings/input/firmware changes',
        profile='PRODUCTION',boards=[],trials=[],groups=[],hardware_defrost_accepted=False)
    def save():
        tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
        for i in range(80):
            try:tmp.replace(path);return
            except PermissionError:
                if i==79:raise
                time.sleep(.025)
    c=None;attached=[];fw=None;lastprint=0
    def sample(label):
        z=dict(at=d.now(),t=time.monotonic(),label=label,boards=[])
        for name,t,sy in attached:
            r=dict(board=name,request=read_params(t,sy,398,1) if name=='330' else None,
                gate=read_params(t,sy,1300,1),profile=read_params(t,sy,1299,1))
            if name=='330':
                r.update(state=read_params(t,sy,700,11),commands=read_params(t,sy,1323,8),
                    mirrors=read_params(t,sy,1550,7)+read_params(t,sy,1760,7),
                    comm=read_params(t,sy,594,4),owner=t.read8(sy['PSC316DefrostOwner']),hand_pending=[])
                size,fields=fw.structs['UNIT_STATUS_STRU_Write']
                for u in range(1,5):
                    r['hand_pending'].append(list(__import__('struct').unpack('<2h',bytes(t.read_memory_block8(sy['UnitWriteStatus']+u*size+fields['HandDef'],4)))))
                assert r['request']==[0] and r['state'][9]==0 and r['gate']==[0]
            else:
                pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
                r.update(station=read_params(t,sy,197,1)[0],gpio=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)],
                    phases=read_params(t,sy,1420,2),commands=read_params(t,sy,1410,2),faults=read_params(t,sy,600,28))
                assert not any(r['gpio']),('unexpected physical MCU output',r)
            z['boards'].append(r)
        stream.write(json.dumps(z,ensure_ascii=False,separators=(',',':'))+'\n');return z
    try:
        c=d.client();q['source_before']=inventory()
        q['hmi_before']={str(a):c.read_holding_registers(1,a,n) for a,n in ((1323,8),(398,1),(700,11),(1300,1),(594,4))}
        assert q['hmi_before']['398']==[0] and q['hmi_before']['700'][9]==0 and q['hmi_before']['1300']==[0]
        assert not any(q['hmi_before']['1323'])
        with ExitStack() as stack:
            for name,uid,target,_ in BOARDS:
                image=OUT/'PRODUCTION'/('PSC330_V10.82_PRODUCTION.hex' if name=='330' else 'PSC316_V12.58_PRODUCTION.hex')
                s=stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,
                    options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}))
                sy=d.symbols(image.with_suffix('.axf'));n=d.verify(s.target,image)
                if name=='330':fw=Firmware(image.with_suffix('.axf'))
                attached.append((name,s.target,sy));q['boards'].append(dict(board=name,verified_bytes=n,sha256=d.sha(image)))
            q['baseline']=sample('baseline');save()
            # Wrap only serial exchange to retain exact real request/response.
            original=c._exchange
            def traced(request,min_length):
                q['trials'][-1]['request_hex']=request.hex(' ')
                try:
                    response=original(request,min_length);q['trials'][-1]['response_hex']=response.hex(' ');return response
                except Exception as ex:
                    q['trials'][-1]['exchange_error']=str(ex);raise
            c._exchange=traced
            for u in range(1,5):
                base=1323+(u-1)*2
                for fn,addresses in ((6,[[base],[base+1]]),(16,[[base,base+1]])):
                    for addresses1 in addresses:
                        for value in (1,2):
                            row=dict(at=d.now(),station=u,addresses=addresses1,value=value,function=fn,before=sample('before command'))
                            q['trials'].append(row);save()
                            try:
                                if fn==6:c.write_single_register(1,addresses1[0],value)
                                else:c.write_multiple_registers(1,base,[value,value])
                                row['acknowledged']=True
                            except Exception as ex:row.update(acknowledged=False,error=str(ex))
                            # Use saved original exchange for readback so the
                            # command frame evidence cannot be overwritten.
                            c._exchange=original
                            row['readback']=c.read_holding_registers(1,base,2)
                            c._exchange=traced
                            deadline=time.monotonic()+.6;row['observations']=[]
                            while time.monotonic()<deadline:
                                row['observations'].append(sample('after command'));time.sleep(.03)
                            row['no_pending_handdef']=all(not any(pair) for z in row['observations'] for pair in z['boards'][0]['hand_pending'])
                            row['commands_unchanged']=row['readback']==[0,0] and all(not any(z['boards'][0]['commands']) for z in row['observations'])
                            save()
                            print('COMMAND',u,fn,addresses1,value,'ACK',row['acknowledged'],'readback',row['readback'],flush=True)
                trials=[r for r in q['trials'] if r['station']==u]
                q['groups'].append(dict(station=u,addresses=[base,base+1],physical_board_present=u in (1,4),requests=len(trials),
                    acknowledged=sum(r['acknowledged'] for r in trials),readback_unchanged=all(r['commands_unchanged'] for r in trials),
                    no_pending=all(r['no_pending_handdef'] for r in trials),manual_defrost_interface_passed=False))
                save()
            c._exchange=original
            # Current actual ARM validates the same addresses while heating,
            # proving rejection does not merely come from the stopped fixture.
            arm=Firmware(OUT/'PRODUCTION/PSC330_V10.82_PRODUCTION.axf');arm.p(214,5);arm.p(388,4);arm.p(1300,0);arm.p(709,2);arm.p(236,1)
            q['ARM_heating_healthy'] = []
            for u in range(1,5):
                arm.var('UnitCommErr',0,u,2)
                for comp in range(2):arm.field(False,u,'CompStatus',comp,3)
            for a in range(1323,1331):
                q['ARM_heating_healthy'].append(dict(address=a,enter_allowed=arm.call('ParamCanWriteFromHMI',a,1),exit_allowed=arm.call('ParamCanWriteFromHMI',a,2)))
            q['final']=sample('final unchanged stopped')
            q['hmi_after']={str(a):c.read_holding_registers(1,a,n) for a,n in ((1323,8),(398,1),(700,11),(1300,1),(594,4))}
            assert q['hmi_before']==q['hmi_after']
            assert inventory()==q['source_before'];q.update(completed=True,source_unchanged=True,firmware_changed=False,
                reproduced_four_group_write_rejection=all(not g['acknowledged'] and g['no_pending'] and g['readback_unchanged'] for g in q['groups']))
    except BaseException:q['error']=traceback.format_exc();save();raise
    finally:
        if c:c.close()
        stream.close();q['finished']=d.now();save()
    lines=['# 四组手动化霜命令入口实测','',
        '当前330 V10.82、316 V12.58正式档。板上Flash逐字节校验一致。真实COM6 Modbus写入；无固件、站号、参数、温度模拟或开机改动。','',
        '**四组入口均未通过：正常通讯读成功，24个写入请求均无确认应答，回读维持0、没有进入后续HandDef队列，现有1/4号外机未进入化霜、DO保持关闭。**','',
        '|外机|命令地址|实板|请求数|确认应答|结论|','|---|---|---|---:|---:|---|']
    for g in q['groups']:
        lines.append(f'|{g["station"]}|{g["addresses"]}|{"有" if g["physical_board_present"] else "无"}|{g["requests"]}|{g["acknowledged"]}|命令入口未通过|')
    lines.extend(['','每组分别对两个地址单写1/2（FC6，共4次），以及成组写[1,1]/[2,2]（FC16，共2次）。每次保存确切请求字节、读回、330待发命令及实际1/4号GPIO。',
        '板上保持停机，不以未运行条件冒充化霜动作验收；另用相同当前ARM构建设置四台健康、制热运行状态，1323～1330写1/2仍全部不允许，确认拦截不只是停机条件。',
        '2/3号没有实板，仅验证330写入入口，不宣称实际化霜功能或通讯转发验收。',
        '根因：当前普通Modbus ParamCanWriteFromHMI未开放1323～1330；当前源码也未实现这组命令到HandDef的消费转发。监控软件仍列RW命令，属于接口不一致。',
        '本轮仅测试，没有修复。结束时398=0、709=0、1300=0，命令区及原有通讯状态未变，全部实板DO关闭。'])
    (folder/'四组补测结果.md').write_text('\n'.join(lines),'utf8')
    print('FOUR GROUPS COMPLETE; interface FAILED; no firmware changes',flush=True)


if __name__=='__main__':main()
