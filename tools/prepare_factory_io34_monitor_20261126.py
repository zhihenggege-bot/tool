"""Four-unit inspection UI and MCGS binding delivery."""
import csv
from build_factory_io34_20261126 import R,OUT

def main():
    p=R/'psc330_monitor_tool/psc330_monitor/app.py'
    raw=p.read_bytes();nl=b'\r\n' if b'\r\n' in raw else b'\n';s=raw.decode('utf8').replace('\r\n','\n')
    def rep(a,z):
        nonlocal s
        assert s.count(a)==1,a;s=s.replace(a,z)
    (OUT/'monitor_app_before.py').write_bytes(raw)
    rep('MONITOR_VERSION = "FFP-2026.11.26a"','MONITOR_VERSION = "FFP-2026.11.26b"')
    labels=('Y00 1#压机','Y01 2#压机','Y02 冷凝风机1','Y03 冷凝风机2','Y04 四通阀1','Y05 四通阀2','Y06 曲轴加热','Y07 双速风机高速')
    extra=''.join(f'    RegisterDef({base+i}, "外机{unit} · {label}", "RW", minimum=0, maximum=1, decoder=decode_map({{0: "停", 1: "手动开"}})),\n' for unit,base in ((3,2892),(4,2900)) for i,label in enumerate(labels))
    rep('    RegisterDef(1318, "330 报警指示 手动（强制 Y05）", "RW",',extra+'    RegisterDef(1318, "330 报警指示 手动（强制 Y05）", "RW",')
    rep('    PollBlock(1300, 19, 1),','    PollBlock(2892, 16, 1),   # V10.79 外机3/4工厂DO点检命令\n    PollBlock(1300, 19, 1),')
    more=''.join(f'        ({unit}, ('+', '.join(f'("{label}", {base+i})' for i,label in enumerate(labels))+')),\n' for unit,base in ((3,2892),(4,2900)))
    rep('    # (外机, 压机, 开度寄存器, 使能寄存器)', '    # (外机, 压机, 开度寄存器, 使能寄存器)')
    marker='    )\n    # (外机, 压机, 开度寄存器, 使能寄存器)'
    rep(marker,more+marker)
    rep('        self._eev_vars: dict[int, tk.StringVar] = {}','        self._do_feedback_vars: dict[tuple[int, int], tk.StringVar] = {}\n        self._eev_vars: dict[int, tk.StringVar] = {}')
    rep('                self._bit_row(box, idx, f"{name} [{addr}]", addr)',
        '                self._bit_row(box, idx, name, addr)\n'
        '                feedback = tk.StringVar(value="316反馈 --")\n'
        '                self._do_feedback_vars[(unit, idx)] = feedback\n'
        '                ttk.Label(box, textvariable=feedback, width=18).grid(row=idx, column=4, padx=8)')
    rep('    def update_values(self, values: dict[int, int]) -> None:\n        for addr, var in self._value_vars.items():',
        '    def update_values(self, values: dict[int, int]) -> None:\n'
        '        for (unit, bit), var in self._do_feedback_vars.items():\n'
        '            online = values.get(1872 + (unit - 1) * 48)\n'
        '            word = values.get(1600 + (unit - 1) * 70)\n'
        '            if online != 1 or word is None:\n'
        '                var.set("316反馈 -- / 离线")\n'
        '            else:\n'
        '                var.set("316反馈 " + ("开" if word & (1 << (8 + bit)) else "关"))\n'
        '        for addr, var in self._value_vars.items():')
    rep('                var.set(f"{v} " + ("输出" if v else "停止"))',
        '                var.set(f"命令 {v} " + ("开" if v else "关"))')
    rep('        self.manual_control_panel = ManualControlPanel(master, self)',
        '        content = self._make_scroll_page(master, horizontal=True)\n        self.manual_control_panel = ManualControlPanel(content, self)')
    rep('V10.78 / V12.58起DO不受过程保护拦截；报警继续显示，双速互锁保留。',
        'V10.79支持四台DO点检；命令与316反馈分别显示，报警和双速互锁保留。')
    s=s.replace('#   [1310..1317] 外机2 Y00~Y07、[1318] 报警指示。','#   [1310..1317] 外机2、[2892..2899] 外机3、[2900..2907] 外机4；[1318] 报警指示。')
    p.write_bytes(s.encode('utf8').replace(b'\n',nl))
    table=R/'mcgs_hmi/外机1至4工厂点检_地址表_20261126.csv.txt'
    with table.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(['变量名','330原始寄存器地址','读写','范围','说明'])
        w.writerow(['R1300_工厂IO点检门禁',1300,'RW','0/1','0正常控制；1工厂点检；完全停机进入，300秒自动退出，不保存'])
        for unit,base in ((1,1302),(2,1310),(3,2892),(4,2900)):
            for i,label in enumerate(labels):w.writerow([f'外机{unit}_{label.replace(" ","_")}_点检命令',base+i,'RW','0/1','1开、0关；须1300=1；RAM命令，不是实际反馈'])
            w.writerow([f'外机{unit}_IO反馈字',1600+(unit-1)*70,'RO','位8～15为Y00～Y07','无符号16位；反馈来自316软件输出，不代表触点实测'])
            w.writerow([f'外机{unit}_在线',1872+(unit-1)*48,'RO','0/1','1在线；0离线，反馈不得当作有效'])
            for comp in (1,2):
                a=220+(unit-1)*4+(comp-1)*2
                w.writerow([f'外机{unit}_EEV{comp}_目标步数',a,'RW','0～500','原有地址，停机手动EEV，独立于1300'])
                w.writerow([f'外机{unit}_EEV{comp}_手动使能',a+1,'RW','0/1','原有保护条件保持；写目标后再使能，核对网关结果'])
    doc=R/'mcgs_hmi/外机3和4工厂点检_MCGS绑定说明_20261126.md'
    doc.write_text('''# 外机3／4工厂点检

配套：330 V10.79、316 V12.58、监控FFP-2026.11.26b。所有地址均为330的原始十进制保持寄存器地址，沿用现有MCGS驱动地址规则，不能再自行加1。

## DO按钮

| 外机 | Y00压机1 | Y01压机2 | Y02风机1 | Y03风机2 | Y04四通阀1 | Y05四通阀2 | Y06曲轴加热 | Y07双速高速 |
|---|---|---|---|---|---|---|---|---|
| 1 |1302|1303|1304|1305|1306|1307|1308|1309|
| 2 |1310|1311|1312|1313|1314|1315|1316|1317|
| 3 |2892|2893|2894|2895|2896|2897|2898|2899|
| 4 |2900|2901|2902|2903|2904|2905|2906|2907|

1. 仅限动力负载断开、继电器／指示灯点检。保持停机请求，确认330[709]=0。
2. 330[388]外机数量必须包含目标台号（测试3／4时应配置4）；316站号分别为3、4，不能两块板同号。
3. 写1300=1。每个点分别放“开”按钮写1、“关”按钮写0；允许操作条件为709=0且1300=1。
4. 另放命令值显示和实际软件DO反馈灯。反馈字依次1600、1670、1740、1810，位8～15对应Y00～Y07；在设备通道映射中按驱动的寄存器位通道拆成开关量。外机3的Y04对应1740的位12，不能绑定2896命令值冒充反馈。下表为CSV文本，不是MCGS工程文件，按现有驱动逐点建立设备通道。
5. 在线字依次1872、1920、1968、2016。只有在线=1时反馈有效，离线显示灰色／通讯异常；不能用命令值冒充动作成功。
6. 完成后先将各命令写0，再1300=0。1300和全部DO点检命令不启用掉电保存，不放入MCGS启动赋值脚本。

1300=0时继续完整正常控制；1300=1才进入原有工厂IO点检规则。过程故障仍报警，点检不受其拦截；双速电气互锁仍保留。330累计300秒退出清空四台命令；316会话300秒上限、10秒断链退出保持。

## EEV原有地址

| 外机 | EEV1目标／使能 | EEV2目标／使能 |
|---|---|---|
|3|228／229|230／231|
|4|232／233|234／235|

EEV为独立停机手动功能，不因1300=1绕过其原有保护。先写目标步数，等待转发回读，再写使能1。外机3网关写状态／错误码为1969／1970，外机4为2017／2018：状态2且错误0才是该次转发确认，不能仅看MCGS写入应答。表内含完整变量点位。

监控软件“手动调试”增加外机3／4全部按钮、命令与316反馈，并支持整页滚动。这里提供绑定表和说明；未改写或下载现场MCP工程。
''','utf8')
    print('MONITOR AND MCGS TABLE PREPARED',flush=True)

if __name__=='__main__':main()
