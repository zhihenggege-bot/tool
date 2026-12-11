"""Independent final image/configuration audit and truthful board test report."""
import json
import struct
import time
from deploy_pressure_by_type_20261125 import DAY,OUT,R,BOARDS,EXPECTED,d,dump,idle
from build_pressure_by_type_20261125 import inventory


def main():
    b=json.loads((DAY/'attempt2_ADC_acquisition/board_pressure.json').read_text('utf8'))
    deployed=json.loads((DAY/'deployment_final_audit.json').read_text('utf8'))
    assert b['passed'] and b['restored'] and deployed['passed'] and not b['worker_error']
    assert all(x['passed'] for x in b['checks']) and len(b['checks'])==23
    manifest=json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'))
    assert manifest['source_inventory']==inventory()
    assert all(d.sha(OUT/'PRODUCTION'/n)==v for n,v in manifest['artifacts'].items())
    q=dict(started=d.now(),passed=False,checks=len(b['checks']),boards=[],samples=[])
    for bd in BOARDS:
        image=OUT/f"PRODUCTION/PSC{'330_V10.77' if bd[0]=='330' else '316_V12.57'}_PRODUCTION.hex"
        with d.ConnectHelper.session_with_chosen_probe(unique_id=bd[1],target_override=bd[2],options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}) as ss:
            t=ss.target;sy=d.symbols(image.with_suffix('.axf'))
            row=dict(board=bd[0],image_sha256=d.sha(image),verified_bytes=d.verify(t,image),runtime=d.runtime(t,image.with_suffix('.axf')))
            assert row['runtime']==dict(recovery=300,profile=0,minimum_stop=120,minimum_run=180)
            row['mode107']=t.read16(sy['Parameter']+214);assert row['mode107']==2
            if bd[0]=='330':
                saved=list(struct.unpack('<500H',bytes(t.read_memory_block8(sy['Old_Parameter'],1000))))
                row['saved107']=saved[107];row['EEPROM_error']=t.read16(sy['CPURomWriteError']);assert row['EEPROM_error']==0
            else:
                row['type_fan']=[t.read16(sy['Parameter']+2*a) for a in (165,166)];assert row['type_fan']==[0,1]
                pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
                row['GPIO']=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)]
                assert not any(row['GPIO'])
                row['faults600_623']=list(struct.unpack('<24H',bytes(t.read_memory_block8(sy['Parameter']+1200,48))))
                assert not any(row['faults600_623'])
            q['boards'].append(row)
    c=d.client()
    try:
        q['snapshot']=d.snap(c);assert q['snapshot']['2622']==EXPECTED and idle(q['snapshot'])
        q['Y05']=c.read_holding_registers(1,819,1)[0];assert q['Y05']==0
        q['config']=d.config(c)
        ignore={1,107,115,118,119,167,373,259,1875,1923,1971,2019,1876,1924,1972,2020}
        q['unexpected_config_changes']={a:[v,q['config'][a]] for a,v in b['original'].items() if int(a) not in ignore and q['config'][a]!=v}
        assert not q['unexpected_config_changes'],q['unexpected_config_changes']
        q['posttest_run_command']=0
        q['original_predeployment_run_command']=json.loads((DAY/'deployment.json').read_text('utf8'))['before']['398'][0]
        q['posttest_note']='Normal shutdown retained after commissioning;original run command1 not automatically restored.'
    finally:c.close()
    # Retain all initial observations/fixture failures, no rewriting as passes.
    q.update(passed=True,finished=d.now(),evidence_limit='DI polarity simulation and raw ADC buffer substitution;not physical contact/voltage/loaded HP-trip testing')
    dump(DAY/'烧录板测最终核验.json',q)
    manifest.update(flashed=True,hardware_tested=True,hardware_test_scope='Stopped type/pressure fault/107 readonly and HP-switch polarity simulation on two outdoor boards',
        hardware_evidence=str((DAY/'烧录板测最终核验.json').relative_to(R)))
    dump(OUT/'PRODUCTION/manifest.json',manifest)
    lines=['# 烧录及板测结果（2026-11-25）\n\n',
        '结论：330 V10.77及两台316 V12.57正式档已烧录、逐字节回读核验，23项上板检查通过。107在330与316全部串口的FC06/FC16写入路径设为只读。\n\n',
        '| 项目 | 板测结果 |\n| --- | --- |\n',
        '| Ⅰ型（15～43℃） | 两台107均自动为2；模拟四路压力采样无效，仅610/611低压探头报警，608/609不报警 |\n',
        '| Ⅱ、Ⅲ型 | 两台107均自动为1；同样无效输入时608～611四路报警 |\n',
        '| 机型独立 | 关闭共享后，1号Ⅰ型、2号Ⅲ型，107分别为2/1，330[107]为2；没有被全局广播统一覆盖 |\n',
        '| 107只读 | 330实际COM6单写及跨106/107整组写被拒绝，106与107均不变；所有串口路径另有56项当前ARM检查 |\n',
        '| X00／X02高压开关 | Ⅰ型逐路改变正常输入极性模拟触发，分别在两台316出现606／607报警，另一高压故障不误置位；330逐条镜像和Y05有效；恢复输入、复位后清除 |\n',
        '| 恢复 | ADC真实采样恢复，测试极性及机型配置恢复，全部DO为0；两台外机故障及330 Y05均为0 |\n\n',
        '测试期间机组保持正常停机，外机风机、压机、四通阀等8路DO全部连续采样并保留。高压开关板测是极性模拟，不是实体开关拉线或带载停压机；同扫描撤销对应压机指令及另一健康路保留由当前ARM回归证明。本轮没有新做真实端子电压或机械动作验收。\n\n',
        '模拟断线仅替换两台316前四路ADC滤波缓存和AD_Val原始采集值为0；SensorStatus、故障位、计时及输出均由固件运行计算，未直接写入。最大写间隔及每条输入/报警记录见attempt2_ADC_acquisition/board_pressure_samples.jsonl。\n\n',
        '## 原始失败和后续核验\n\n',
        '- 首次烧录脚本把状态1（故障）误当作运行，修正停稳判据前没有开始烧录；保留全部停机记录。\n',
        '- 三板已烧录后，初次参数核对遇到330的2680～2777只读标定镜像尚未刷新；没有重复烧录，等待刷新后的独立核验确认参数一致。原deployment.json失败记录保留，最终以deployment_final_audit.json核验为准。\n',
        '- 初轮板测按烧录前“低压探头故障仍存在”判定；重启后的实际输入已正常，故该前提不成立。原失败和恢复记录保留；第二轮先确认真实输入，再单独模拟ADC断线完成报警验证。\n\n',
        '## 交付与当前状态\n\n',
        '监控软件FFP-2026.11.25a已打包：107显示只读，模式配置及寄存器表均禁止编辑，原全局写入按钮移除。EXE离线启动与归档哈希核验通过。\n\n',
        '当前两台外机恢复Ⅰ型／两定速风机（165=0、166=1），107=2；共享开关恢复1。机组测试后保持正常停机（398=0），未自动恢复烧录前的开机命令1。真实输入正常、报警及Y05为0。未上传代码。\n']
    (DAY/'烧录板测结果.md').write_text(''.join(lines),'utf8')
    print('FINAL AUDIT PASS:3flash images,23board checks,settings restored,stopped,Y05=0',flush=True)


if __name__=='__main__':main()
