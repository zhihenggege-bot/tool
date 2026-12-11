"""Summarize final current-build evidence without replacing failed attempts."""
import json
from build_factory_io_20261126 import R,OUT,DAY,inventory
import deploy_production_v1064_v1246_20261118 as d

def main():
    arm=json.loads((DAY/'ARM_regression.json').read_text('utf8'))
    final=json.loads((DAY/'deployment_final_audit.json').read_text('utf8'))
    board=json.loads((DAY/'board_DO_sweep_attempt2.json').read_text('utf8'))
    final_board=json.loads((DAY/'board_final_audit.json').read_text('utf8'))
    pack=json.loads((DAY/'monitor_package.json').read_text('utf8'))
    manifest=json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'))
    assert all(x['passed'] for x in (arm,final,board,final_board,pack))
    assert inventory()==manifest['source_inventory']
    assert all(d.sha(OUT/'PRODUCTION'/n)==h for n,h in manifest['artifacts'].items())
    timeout=next(row for row in board['checks'] if row['name'].startswith('real300s automatic'))
    baseline=board['before'];after=final_board['after']
    h=d.now()
    text=f'''# 工厂IO点检变更及板测结果

报告时间：{h}。用户确认1300～1318用于动力负载未接的工厂电柜IO点检，并确认当前负载均已断开、仅测继电器／指示灯。

## 操作模式边界

- **1300=0：正常真实环境。** 正常故障保护、环温许可、EEV预开及到位等待、最短开停、错峰等原有规则正常执行。
- **1300=1：工厂IO点检。** 仅限负载断开，DO按点检命令独立输出，不由过程传感器、环温、压机禁用或风机运行条件阻断。
- 仍使用正式时序固件，1299=0，不切换BENCH档。没有增加其它点检模式选择寄存器，地址块没有变化。

## 固件与实现

330 V10.78，两台316 V12.58，均2026-11-26正式构建。两工程均0错误0警告，三板烧录后逐字节回读与新HEX一致。

330保留完全停机入口、累计300秒自动退出；改为故障不拦截工厂DO点检。330[1301]送风点检拥有最终继电器输出；1318仍只能强制点亮，不能抑制真实报警。

316将点检最终输出与正常运行输出保护分开，只在有效1300=1会话中使用工厂DO。所有8个物理DO均可逐点检查，包括当前机型未使用的端子。双速风机高低速互锁保留：类型0的Y02/Y07、类型3的Y03/Y07互斥，高速优先。DO点检不自动生成AO调速电压。

316独立300秒上限；330点检帧10秒未刷新则退出、清命令和输出，失联／超时后的旧门禁1不能自行重开，需要明确0→1授权。帧刷新不延长300秒会话。

正常控制下涉及的环温、EEV、温湿度PID、化霜、风机及压机控制函数未改动；新增分支只在工厂点检生效。EEV手动是另一套功能，原有门禁没有改变。本次没有处理此前119回退等其它问题。

## 验证结果

| 范围 | 结果 |
| --- | --- |
| 新ARM机器码离线执行 | {len(arm['checks'])}项通过：五种风机点检、单点与组合、故障／环温／禁用不拦截、双速互锁、10秒失联、300秒不被帧续期、明确退出及重新授权、330停机入口与分台转发 |
| 1300=0正常输出回归 | 新旧版本1536组输出对比一致，覆盖六种合法配套、风机输出组合、故障、环温禁止和禁用条件 |
| 三板Flash及正式参数 | 全部新HEX回读一致；300秒环温、正式档1299=0、最低停机120／运行180秒保持 |
| 板上外机1和外机2 | 16路DO逐点开／关通过，只打开指定输出，其余输出保持关 |
| 有效故障下点检 | 经正常极性参数模拟两路高压开关报警；606／607、整机故障和报警保留，点检DO仍可独立输出；压机无需风机先开 |
| 330送风继电器 | 点检开／关的软件输出验证通过 |
| 真实300秒退出 | 不缩时；从330发门禁请求到两台外机输出和门禁全部退出，首次确认约{timeout['elapsed_since_gate_request_s']:.2f}秒，含通讯和采样延迟 |
| 监控软件 | FFP-2026.11.26a更新点检名称、条件和提示；EXE界面离线启动通过，未自动打开串口；ZIP内容哈希验证通过 |

板测共{len(board['checks'])}个检查通过。外机读取MCU GPIO输出寄存器；330读取最终output数组。本轮未测物理继电器触点电阻／端子电压，不能把软件证据称为触点验收完成。

## 现场变化与原始失败保留

初始诊断时两台316均有610／611低压探头故障；本次烧录复位后，真实采样恢复健康，第一次扫点脚本因仍要求这两个故障必须存在而提前退出，尚未发点检命令。`board_DO_sweep.json`保留该失败。本轮不把复位后读数变化归因于代码修复，也不认定探头接线已验收。

第二次通过正常Modbus极性参数2／4建立606／607机械高压报警测试条件，不写ADC、故障、输出或计时器RAM。结束先清工厂门禁／命令、恢复原极性，再按正常复位流程处理本次报警。扫点脚本结束时高压报警尚未消除；随后独立核对两台316已收到原极性且实际调整后输入恢复正常，再下发正常复位，全部外机逐条报警及330 Y05反馈归零。原扫点结束状态保留，最终状态以`board_final_audit.json`为准。

`deployment.json`保留最初参数核对失败：程序过早读取未填满的共享及外机镜像。重新读取后设置一致，独立`deployment_final_audit.json`验证通过，未再次烧录。网关每台48字的尾部42～47为状态／回执，未作为保存参数比较。

## 收尾

330[398]={after['398'][0]}、[709]={after['709'][0]}；1300～1318全部0。两台外机输出在300秒退出时已确认全部关闭。高压开关极性恢复原值，点检未恢复为开启。最终330 Y05软件反馈={after['819'][0]}；逐条故障见原始JSON。

## 文件

- `source_changes.diff`：固件窄范围改动。
- `ARM_regression.json`：离线全部检查。
- `deployment_final_audit.json`：最终烧录与参数核验；原失败另保留。
- `board_DO_sweep_attempt2.json`、`board_DO_samples_attempt2.jsonl`：板测判据、Modbus写入、原始连续采样及输出变化时间。
- `board_final_audit.json`：恢复原极性、正常复位、最终两台全部DO关闭且故障清零。
- `monitor_package.json`：监控包与源码／EXE哈希。
- `mcgs_hmi/工厂IO点检_1300_使用说明_20261126.md`：地址及使用规则。
- `监控工具_FFP-2026.11.26a.zip`：配套监控包。

没有自动上传、提交或推送代码。
'''
    (DAY/'变更及板测结果.md').write_text(text,'utf8')
    manifest.update(flashed=True,hardware_tested=True,hardware_scope='disconnected-load cabinetDO via normal Modbus;GPIO observation;no physical contact voltage measurement',board_evidence=str((DAY/'board_DO_sweep_attempt2.json').relative_to(R)))
    (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(manifest,indent=2),'utf8')
    print('FINAL REPORT PASS',len(board['checks']),timeout['elapsed_since_gate_request_s'],flush=True)

if __name__=='__main__':main()
