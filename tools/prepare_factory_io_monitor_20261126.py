"""Update factory inspection labels, preserving unrelated monitor behavior."""
from pathlib import Path
import json
from build_factory_io_20261126 import R,OUT,DAY

def main():
    p=R/'psc330_monitor_tool/psc330_monitor/app.py';s=p.read_text('utf8')
    backup=OUT/'monitor_app_before.py';assert not backup.exists();backup.write_bytes(p.read_bytes())
    changes=[
      ('MONITOR_VERSION = "FFP-2026.11.25a"','MONITOR_VERSION = "FFP-2026.11.26a"'),
      ('#   门禁条件：SysStep==0、无系统/通讯故障；300 秒无操作自动退出并清零。','#   工厂IO点检：仅限动力负载断开；SysStep==0；累计300秒退出，不因操作续时。\n#   配套330 V10.78/316 V12.58：传感器、环温、风机及压机保护不阻断点检DO；双速电气互锁保留。'),
      ('RegisterDef(1300, "手动调试门禁（1=允许；需停机）", "RW",','RegisterDef(1300, "工厂IO点检门禁（仅限负载未接；需停机）", "RW",'),
      ('note="⛔ 置 0 会强制灭掉 Y05，连真实故障也不亮；仅供调试"','note="仅强制点亮；置0恢复故障驱动，不能压灭真实报警"'),
      ('① 手动调试（必须先开门禁 [1300]=1，且机组停机；300 秒自动退出）','① 工厂IO点检 [1300]（负载须断开；停机进入，累计300秒退出）'),
      ('self._bit_row(gate, 0, "手动调试门禁 [1300]", 1300)','self._bit_row(gate, 0, "工厂IO点检门禁 [1300]", 1300)'),
      ('外机手动调试（需停机 + [1300]=1；改一路自动整块下发）','外机工厂IO点检（负载未接；停机 + [1300]=1；改一路整块下发）'),
    ]
    for a,b in changes:
        assert s.count(a)==1,a;s=s.replace(a,b)
    marker='        self._bit_row(gate, 0, "工厂IO点检门禁 [1300]", 1300)'
    s=s.replace(marker,'        ttk.Label(inner, text="仅限动力负载已断开的电柜点检。V10.78 / V12.58起DO不受过程保护拦截；报警继续显示，双速互锁保留。",\n                  foreground="#a33", wraplength=900).pack(fill="x", before=gate, pady=(0, 6))\n'+marker)
    p.write_text(s,'utf8')
    (DAY/'monitor_change.json').write_text(json.dumps(dict(version='FFP-2026.11.26a',scope='factory cabinet DO labels and precise runtime prerequisites; EEV controls unchanged'),ensure_ascii=False,indent=2),'utf8')

if __name__=='__main__':main()
