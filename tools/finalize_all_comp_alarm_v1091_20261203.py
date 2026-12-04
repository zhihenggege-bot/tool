"""Use unchanged board acceptance with final330 version and retained failure."""
from build_all_comp_alarm_v1091_20261203 import R


def main():
    path = R/'tools/finalize_all_comp_latch_v1266_20261203.py'
    source = path.read_text('utf8')
    a = 'from build_all_comp_latch_v1266_20261203 import R, OUT, DAY, inventory'
    b = 'from build_all_comp_alarm_v1091_20261203 import R, OUT, DAY, inventory'
    assert a in source
    source = source.replace(a, b).replace('10.90', '10.91')
    a = "    for stage in lp['stages']:\n        rows = [z for z in main_rows if z['phase'] == stage['label']]"
    b = "    lp_rows = records(DAY/lp['source_record'].replace('.json', '_整机锁定及DO.jsonl')) if lp.get('reused') else main_rows\n    for stage in lp['stages']:\n        rows = [z for z in lp_rows if z['phase'] == stage['label']]"
    assert a in source
    source = source.replace(a, b, 1)
    # Create a new independent final report, preserving the original revision
    # and all failed deployment/board evidence in the parent directory.
    a = "    text = report.read_text('utf8')"
    b = "    text = report.read_text('utf8') if report.exists() else (DAY.parent/'修复及测试报告.md').read_text('utf8')"
    assert a in source
    source = source.replace(a, b, 1)
    a = "    report.write_text(text, 'utf8')"
    b = '''    text += '\\n## 板测发现的报警汇总缺口及修复\\n\\n'
    text += '首次330 V10.90＋316 V12.66板测确认：单项低压报警自动消除后，316整机锁定保持，330[2598／2599]仍为16，但Y05报警输出清除。失败记录完整保留在上级目录。330原汇总未纳入外机分层状态bit4；本次只在DispAction.c的报警汇总中纳入已配置、通讯正常外机的实时bit4，并将330升至V10.91。控制、PID、保护时序和316二进制均未改。四台×256种状态组合及相关回归共1219项ARM检查通过。正常环温等待bit5／bit7不会由此新增路径报警。\\n\\n'
    text += '330首次烧录全量校验在0x08023000区域未通过，未启动该镜像并保留失败；随后三次局部读取、两次全量字节读取及独立32位对齐全量读取一致，才重启。首次差异未能复现、原因未确定，不把失败抹成通过。最终恢复验收另有记录，330及两台316均再次完整校验，原参数和累计时长保持。重启初次Modbus尚未就绪的失败记录亦保留，后续正常回读通过。\\n\\n'
    text += '首轮一条采样读到UnitLevelFault在每轮清零／重算期间的瞬时0，独立锁存、发布状态16及GPIO始终正确；保留原样本。复测保留首次读值，并仅对该内部诊断变量进行最多4次、间隔1ms的复读，不修改RAM、不放宽独立锁存、发布状态、实际GPIO和Y05判据。\\n\\n'
    text += '单路低压两台板通过记录沿用首轮已完成场景（330 V10.90、316 V12.66），未误标为V10.91重复通过。该路控制及316镜像未变；本轮重新执行失败的双低压，以及两台板各自的单路／双路排气探头故障、整机锁定和报警反馈。真实Modbus状态及报警读取见板测记录hmi_fault_reads。\\n'
    report.write_text(text, 'utf8')'''
    assert a in source
    source = source.replace(a, b, 1)
    namespace = {'__name__': 'final_alarm_acceptance', '__file__': str(path)}
    exec(compile(source, str(path), 'exec'), namespace)
    namespace['main']()


if __name__ == '__main__': main()
