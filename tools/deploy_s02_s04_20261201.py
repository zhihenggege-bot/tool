"""Deploy S02/S04 production fixes to three stopped boards, with backups/readback."""
import json
import struct
import time
import traceback
import sys

import deploy_production_v1064_v1246_20261118 as d
from build_normal_stop_v1070_20261119 import inventory
from diagnose_manual_do_20261126 import BOARDS
from deploy_s05_exhaust_index_20261201 import gpio

ROOT = d.R
OUT = ROOT / '.codex-tmp/s02_s04_v1084_v1260_20261201/PRODUCTION'
DAY = ROOT / '测试证据/S02_S04修复_V1084_V1260_20261201'
OLD = {
    '330': ROOT / '.codex-tmp/defrost_clock_v1259_20261130/PRODUCTION/PSC330_V10.83_PRODUCTION.hex',
    '316': ROOT / '.codex-tmp/s05_exhaust_index_20261201/PRODUCTION/PSC316_V12.59_S05_PRODUCTION.hex',
}
NEW = {b: OUT / f'PSC{b}_V{v}_PRODUCTION.hex' for b, v in [('330', '10.84'), ('316', '12.60')]}


def cfg(t, sy, kind):
    blocks = ((1, 499), (1229, 60), (1298, 2), (1319, 81), (1830, 192), (2680, 98)) if kind == '330' else ((1, 499), (1298, 2))
    return {str(a + i): v for a, n in blocks
            for i, v in enumerate(struct.unpack('<'+'H'*n,
                bytes(t.read_memory_block8(sy['Parameter'] + 2 * a, n * 2))))}


def main():
    path = DAY / 'deployment.json'
    resume = '--resume' in sys.argv
    if resume:
        q = json.loads(path.read_text('utf-8'))
        recovery = json.loads((DAY / '首次烧录USB中断_重连读回.json').read_text('utf-8'))
        assert recovery['passed'] and recovery['reset_after_complete_verification']
        row = next(r for r in q['boards'] if r['board'] == recovery['board'])
        row.update(programmed=True, verified_bytes=recovery['verified_bytes'],
                   image_sha256=d.sha(NEW['316']), recovery_verified=True)
        q.setdefault('prior_errors', []).append(q.pop('error', None))
    else:
        assert not path.exists(), 'Preserve existing deployment; diagnose before retry'
        q = dict(started=d.now(), authorization='认真查找原因并修复代码+板上在线测试！',
                 scope=__doc__, boards=[], passed=False)

    def save():
        path.write_text(json.dumps(q, ensure_ascii=False, indent=2), 'utf-8')

    def check_stopped():
        c = d.client()
        try:
            snap = d.snap(c)
            assert c.read_holding_registers(1, 398, 1) == [0]
            assert c.read_holding_registers(1, 709, 1) == [0]
            assert c.read_holding_registers(1, 1300, 1) == [0]
            return snap
        finally:
            c.close()

    try:
        m = json.loads((OUT / 'manifest.json').read_text('utf-8'))
        assert m['source_inventory'] == inventory()
        assert all(d.sha(OUT / n) == h for n, h in m['artifacts'].items())
        assert json.loads((DAY / 'ARM回归.json').read_text('utf-8'))['passed']
        if not resume:
            q['before330'] = check_stopped()
        else:
            q['resume330'] = check_stopped()
        save()
        for name, uid, target, _ in BOARDS:
            if resume:
                break
            kind = '330' if name == '330' else '316'
            with d.ConnectHelper.session_with_chosen_probe(
                    unique_id=uid, target_override=target,
                    options={'connect_mode': 'attach', 'resume_on_disconnect': True,
                             'frequency': 200000}) as ss:
                t = ss.target
                sy = d.symbols(OLD[kind].with_suffix('.axf'))
                row = dict(board=name, kind=kind, probe=uid,
                           old_verified_bytes=d.verify(t, OLD[kind]),
                           settings_before=cfg(t, sy, kind))
                if kind == '316':
                    row['station'] = t.read16(sy['Parameter'] + 394)
                    row['gpio_before'] = gpio(t)
                    assert row['station'] in (1, 2)
                    assert not any(row['gpio_before'][i] for i in (0, 1, 2, 3, 4, 5, 7))
                q['boards'].append(row)
                save()
        # Program316 first;330 is stopped and continues sending zero run requests.
        for row in sorted(q['boards'], key=lambda r: r['kind'] == '330'):
            if row.get('programmed') and row.get('verified_bytes'):
                continue
            kind = row['kind']
            info = next(b for b in BOARDS if b[0] == row['board'])
            with d.ConnectHelper.session_with_chosen_probe(
                    unique_id=info[1], target_override=info[2],
                    options={'connect_mode': 'attach', 'resume_on_disconnect': False,
                             'frequency': 200000}) as ss:
                t = ss.target
                freeze_address, freeze_mask = (0xE0042008, 0x1800) if kind == '330' else (0xE0042004, 0x300)
                t.halt()
                old_debug = t.read32(freeze_address)
                began = complete = False
                try:
                    t.write32(freeze_address, old_debug | freeze_mask)
                    sizes = (524288, 131072) if kind == '330' else (262144, 49152)
                    for label, address, size in (('flash', 0x08000000, sizes[0]), ('sram', 0x20000000, sizes[1])):
                        backup = DAY / f'{row["board"]}_before_{label}.bin'
                        assert not backup.exists()
                        backup.write_bytes(b''.join(bytes(t.read_memory_block8(a, min(4096, address + size - a)))
                                                    for a in range(address, address + size, 4096)))
                        row[label + '_backup'] = dict(file=backup.name, sha256=d.sha(backup))
                    save()
                    t.reset_and_halt()
                    t.write32(freeze_address, t.read32(freeze_address) | freeze_mask)
                    row['programming_started'] = d.now()
                    began = True
                    save()
                    d.FileProgrammer(ss, chip_erase='sector', trust_crc=False).program(str(NEW[kind]))
                    row.update(programmed=True, verified_bytes=d.verify(t, NEW[kind]),
                               image_sha256=d.sha(NEW[kind]))
                    complete = True
                    save()
                finally:
                    if complete:
                        t.write32(freeze_address, old_debug)
                        t.reset()
                    elif not began:
                        t.write32(freeze_address, old_debug)
                        t.resume()
                    else:
                        t.halt()
                        row['recovery_required'] = True
                        save()
            print('S02 S04 FLASH VERIFIED', row['board'], flush=True)
        time.sleep(25)
        q['after330'] = check_stopped()
        for row in q['boards']:
            kind = row['kind']
            info = next(b for b in BOARDS if b[0] == row['board'])
            with d.ConnectHelper.session_with_chosen_probe(
                    unique_id=info[1], target_override=info[2],
                    options={'connect_mode': 'attach', 'resume_on_disconnect': True,
                             'frequency': 200000}) as ss:
                t = ss.target
                sy = d.symbols(NEW[kind].with_suffix('.axf'))
                row['final_verified_bytes'] = d.verify(t, NEW[kind])
                row['settings_after'] = cfg(t, sy, kind)
                row['settings_differences'] = {a: [v, row['settings_after'][a]] for a, v in row['settings_before'].items()
                                              if row['settings_after'][a] != v}
                # These addresses are derived operating mirrors, not persistent configuration.
                allowed = {1, 107, 115, 118, 119, 166, 167, 259, 373}
                if kind == '330':
                    allowed.update(range(1374, 1386))  # live NTC raw diagnostics
                    allowed.update(1830 + 48*u + i for u in range(4) for i in range(42, 47))
                row['unexpected_settings_differences'] = {a: v for a, v in row['settings_differences'].items()
                                                         if int(a) not in allowed}
                assert not row['unexpected_settings_differences'], row['unexpected_settings_differences']
                row['runtime'] = d.runtime(t, NEW[kind].with_suffix('.axf'))
                assert row['runtime']['profile'] == 0
                if kind == '316':
                    row['gpio_after'] = gpio(t)
                    assert not any(row['gpio_after'][i] for i in (0, 1, 2, 3, 4, 5, 7))
                save()
        c = d.client()
        try:
            q['versions_after'] = c.read_holding_registers(1, 2622, 18)
            assert q['versions_after'] == [330, 10, 84, 2026, 12, 1] + [316, 12, 60, 2026, 12, 1] * 2
        finally:
            c.close()
        q.update(passed=True, finished=d.now())
        m['flashed'] = True
        (OUT / 'manifest.json').write_text(json.dumps(m, ensure_ascii=False, indent=2), 'utf-8')
        save()
    except BaseException:
        q.update(error=traceback.format_exc(), finished=d.now())
        save()
        raise
    print('S02 S04 DEPLOYMENT PASS:330 V10.84;two316 V12.60; settings retained', flush=True)


if __name__ == '__main__':
    main()
