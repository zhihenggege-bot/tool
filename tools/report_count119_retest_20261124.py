"""Audit natural board trace and offline ARM causal comparisons."""
import bisect
import json
import struct
import time
from contextlib import ExitStack
from pathlib import Path
import board_room_PID_v1076_20261124 as b


def main():
    day=b.DAY/'119回退专项复测'
    q=json.loads((day/'board.json').read_text('utf8'))
    cause=json.loads((day/'trace_summary.json').read_text('utf8'))
    arm=json.loads((day/'ARM因果对照.json').read_text('utf8'))
    assert q['restored'] and cause['restored'] and cause['four_compressor_hold_completed']
    assert not cause['trace_error'] and cause['trace_thread_ended']
    assert len(q['phases'])==1 and q['phases'][0]['passed']
    assert arm['passed'] and len(arm['cases'])==18
    rows=[json.loads(line) for line in (day/'samples.jsonl').read_text('utf8').splitlines()]
    trace=[json.loads(line) for line in (day/'119_save_trace.jsonl').read_text('utf8').splitlines()]
    times=[r['t'] for r in rows];stable={};examples={};direct=[];edges=[]
    for z in trace:
        i=bisect.bisect_right(times,z['t'])-1
        if i<0 or i+1>=len(rows):continue
        lo,hi=rows[i:i+2]
        left=[x for o in lo['outdoor'] for x in o['gpio'][:2]]
        right=[x for o in hi['outdoor'] for x in o['gpio'][:2]]
        if left!=right or hi['t']-lo['t']>1 or z['ended']>hi['read_ended']:continue
        n=sum(left)
        if n!=z['feedback_running_count']:continue
        pair=f"GPIO{n}_119={z['actual119']}"
        stable[pair]=stable.get(pair,0)+1
        if n>2 and z['actual119']!=n:
            key=str(n)
            if len(examples.setdefault(key,[]))<4:examples[key].append(z)
        if (n>2 and z['save_pre']==dict(state=1,index=119)
            and z['save_post']==dict(state=0,index=119)
            and z['actual119_after']==z['save_shadow119'] and z['actual119_after']<n):
            direct.append(z)
    assert '3' in examples and '4' in examples,examples
    for before,after in zip(rows,rows[1:]):
        for bi,(lo,hi) in enumerate(zip(before['outdoor'],after['outdoor'])):
            for c,(old,new) in enumerate(zip(lo['gpio'],hi['gpio'])):
                if old!=new:edges.append(dict(at=after['at'],board=bi+1,channel=c,
                    function=('comp1','comp2','fan1','fan2low','fourway1','fourway2','heater','fan2high')[c],
                    old=old,new=new,lower_t=before['t'],upper_t=after['read_ended']))
    assert not any(any(z['values'][str(a)] for a in range(594,627))
        or z['values']['710'] or any(v for o in z['outdoor'] for v in o['faults']) for z in rows)
    assert not any(any(o['gpio'][4:6]) for z in rows for o in z['outdoor'])
    stimulus=q['raw_inputs'][0]
    controlled=[r for r in rows if r['label']=='room32 set24 naturally load four compressors'
        and r['t']>=stimulus['t']+2]
    assert all(r['room10']==320 for r in controlled)
    restoration={}
    with ExitStack() as stack:
        c=b.d.client();stack.callback(c.close)
        actual=b.d.config(c)
        changed={a:[v,actual[a]] for a,v in q['original'].items()
            if int(a) not in (1,115,118,119,167,373,1875,1923,1971,2019) and actual[a]!=v}
        assert not changed,changed
        restoration['configuration_mismatches']=changed
        restoration['images']=[];outdoor_targets=[]
        for board in b.dep.BOARDS:
            image=b.dep.NEW if board[0]=='330' else board[6]
            ss=stack.enter_context(b.d.ConnectHelper.session_with_chosen_probe(unique_id=board[1],target_override=board[2],
                options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}))
            restoration['images'].append(dict(board=board[0],verified_bytes=b.d.verify(ss.target,image),
                runtime=b.d.runtime(ss.target,image.with_suffix('.axf'))))
            if board[0]=='330':t=ss.target;sy=b.d.symbols(image.with_suffix('.axf'))
            else:outdoor_targets.append(ss.target)
        touched={r['address'] for r in q['writes']}
        deadline=time.monotonic()+150
        while True:
            saved=list(struct.unpack('<500H',bytes(t.read_memory_block8(sy['Old_Parameter'],1000))))
            pending={a:[saved[a],actual[str(a)]] for a in touched if saved[a]!=actual[str(a)]}
            if not pending:break
            assert time.monotonic()<deadline,pending
            time.sleep(.25)
        restoration['touched_settings']={str(a):dict(original=q['original'][str(a)],current=actual[str(a)],saved=saved[a]) for a in touched}
        assert all(v['original']==v['current']==v['saved'] for v in restoration['touched_settings'].values())
        restoration['EEPROM_error']=t.read16(sy['CPURomWriteError']);assert restoration['EEPROM_error']==0
        restoration['max119']=t.read16(sy['Parameter_max']+119*2);assert restoration['max119']==2
        restoration['snapshot']=b.d.snap(c)
        assert restoration['snapshot']['398']==q['initial']['398']
        restoration['room10']=b.signed(c.read_holding_registers(1,738,1)[0])
        restoration['Y05']=c.read_holding_registers(1,819,1)[0];assert restoration['Y05']==0
        # Confirm what an ordinary monitor receives; no serial client is opened
        # while the main bench owns COM6. Retain changing-state samples too.
        restoration['Modbus_count_samples']=[]
        for _ in range(40):
            before=[(o.read16(0x40010c0c)>>12)&3 for o in outdoor_targets]
            observed=c.read_holding_registers(1,118,2)
            after=[(o.read16(0x40010c0c)>>12)&3 for o in outdoor_targets]
            restoration['Modbus_count_samples'].append(dict(at=b.d.now(),target118=observed[0],actual119=observed[1],
                GPIO_before=before,GPIO_after=after,stable=before==after,
                GPIO_count=sum(int(v).bit_count() for v in before)))
            time.sleep(.04)
    result=dict(finished=b.d.now(),reproduction_confirmed=True,firmware_modified=False,
        display_count_accepted=False,natural_loading_passed=True,
        stable_GPIO_count_display_pairs=stable,rollback_examples=examples,
        directly_observed_save_stage_transitions=direct,output_edges=edges,
        input_stable_samples=len(controlled),maximum_raw_input_write_gap_s=max(r['input_max_write_gap_s'] for r in controlled),
        ARM_cases=18,restoration=restoration)
    modbus_high=[s for s in restoration['Modbus_count_samples'] if s['stable'] and s['GPIO_count']>2]
    result['ordinary_Modbus_high_count_samples']=len(modbus_high)
    result['ordinary_Modbus_high_count_note']='Post-restoration Modbus reads are a separate observation;zero high-count samples cannot establish whether3/4 rollback was exposed over the serial port.'
    (day/'复测核验.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    text=['# 119实际台数回退专项复测\n\n',
        '结论：板上再次复现，根因确认。当前330 V10.76、两台316 V12.56正式档，未修改或烧录固件，未写台数、保存状态、上限、计时、故障或执行输出。仅模拟室温32℃、正常设定24℃，暂时隔离湿度及辅助加热，保留原PID系数和正式启停保护。\n\n',
        '## 当前板上证据\n\n',
        f"四台压机DO持续运行60秒验收完成。共抓取{len(trace)}组保存状态及台数，按相邻逐路GPIO不变窗口筛选，3台和4台时均发现119回退。直接抓到保存状态119的1→0转换并读到旧值的样本：{len(direct)}组。\n\n",
        '| 稳定GPIO数量与119读数 | 记录组数 |\n| --- | --- |\n']
    for pair,count in sorted(stable.items()):text.append(f'| {pair} | {count} |\n')
    text.extend(['\n故障项及Y05均为0，制冷四通阀保持关闭。119回退时，逐路压机GPIO和330收到的运行反馈仍为3台或4台；不是压机DO真的跟着停到2台。不同板及内存读数非原子采样，边沿窗口不用于上述稳定段判断。\n\n',
        '## 源码与当前ARM代码因果证据\n\n',
        '1. IndoorRefreshRunningCompNum按逐路反馈正确统计，119得到3或4。\n',
        '2. ParameterInit仅将118最大值放宽为8；119的静态最大值仍为2。\n',
        '3. WriteParamaterEEprom扫描到119，发现当前3/4超过最大值2，执行Parameter[119]=Old_Parameter[119]，回退为旧值；下个统计扫描又变回3/4。\n',
        '4. 离线执行当前板上相同AXF，共18组对照：原上限2时，3～8全部被回退；仅在模拟器RAM把119上限改为8后，0～8全部保持正确，保存及再次统计也正确。仅EEPROM字节接口使用桩函数，未在板上改变上限。详细写内存指令地址见ARM因果对照.json。\n\n',
        '这处问题不能靠调整PID系数解决。正常目标与实际之间的等待仍受PID、最低启停、错峰、EEV准备控制；这些与119读数被回退属于不同原因。此次未发现119回退伴随压机DO误停，但未据此宣称所有运行场景均不受影响。\n\n',
        f'补充：恢复后另采普通Modbus读数40组，其中稳定3/4台样本为{len(modbus_high)}组。原始数据保留；若为0，本轮串口抽样不能单独证明监控端在3/4台时也读到了回退，已确认的是板上实时内存回退及其ARM代码原因。\n\n',
        '建议后续最小修复：119的有效范围同步为0～8，避免正确台数被当成越界；119为实时统计值，是否进一步排除断电保存应单独评估，避免顺带改动其它保存逻辑。本轮按用户要求复测、找原因，尚未实施修复。\n\n',
        '## 恢复与限制\n\n',
        '临时设置及保存缓存逐项核对恢复，真实室温采样已恢复，保留原开机指令；三板镜像一致、正式保护时间不变。软件GPIO及运行反馈不替代继电器触点、电流或机械运行测量。完整DO时刻见复测核验.json，原始逐条记录保留。\n'])
    (day/'复测结论.md').write_text(''.join(text),'utf8')
    print('COUNT119 AUDIT PASS:board reproduced3/4 rollback;18 ARM causal comparisons;settings restored')


if __name__=='__main__':main()
