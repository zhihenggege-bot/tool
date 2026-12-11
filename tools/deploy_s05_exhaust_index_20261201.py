"""Flash the S05-only candidate to two stopped316 boards; preserve330/EEPROM."""
import json
import time
import traceback

import deploy_production_v1064_v1246_20261118 as d
from build_normal_stop_v1070_20261119 import inventory
from diagnose_manual_do_20261126 import BOARDS, read_params
from deploy_defrost_clock_v1259_20261130 import gpio

ROOT = d.R
DAY = ROOT / '测试证据/S05排气探头索引修复_20261201'
BASE = ROOT / '.codex-tmp/defrost_clock_v1259_20261130/PRODUCTION'
PACKAGE = ROOT / '.codex-tmp/s05_exhaust_index_20261201/PRODUCTION'
IMAGE = PACKAGE / 'PSC316_V12.59_S05_PRODUCTION.hex'
PATH = DAY / 'deployment.json'


def settings(t, sy):
    return {str(a + i): v for a, n in ((25, 8), (41, 5), (165, 43),
                                      (302, 48), (486, 8), (1298, 2))
            for i, v in enumerate(read_params(t, sy, a, n))}


def main():
    assert not PATH.exists(), 'Preserve deployment evidence; inspect before retrying'
    q = dict(started=d.now(), authorization='烧录在线验证！', scope=__doc__,
             boards=[], passed=False, flashed_330=False)

    def save():
        PATH.write_text(json.dumps(q, ensure_ascii=False, indent=2), 'utf-8')

    try:
        manifest = json.loads((PACKAGE / 'manifest.json').read_text('utf-8'))
        assert inventory() == manifest['source_inventory']
        assert json.loads((DAY / 'ARM离线回归.json').read_text('utf-8'))['passed']
        assert all(d.sha(PACKAGE / n) == h for n, h in manifest['artifacts'].items())
        c = d.client()
        try:
            q['before330'] = d.snap(c)
            assert c.read_holding_registers(1, 398, 1) == [0]
            assert c.read_holding_registers(1, 709, 1) == [0]
            assert c.read_holding_registers(1, 1300, 1) == [0]
        finally:
            c.close()
        save()
        for name, uid, target, _ in BOARDS:
            image = BASE / ('PSC330_V10.83_PRODUCTION.hex' if name == '330'
                            else 'PSC316_V12.59_PRODUCTION.hex')
            with d.ConnectHelper.session_with_chosen_probe(
                    unique_id=uid, target_override=target,
                    options={'connect_mode': 'attach', 'resume_on_disconnect': True,
                             'frequency': 200000}) as ss:
                t = ss.target
                verified = d.verify(t, image)
                if name == '330':
                    q['unchanged330_verified_bytes'] = verified
                    continue
                sy = d.symbols(image.with_suffix('.axf'))
                row = dict(board=name, probe=uid, old_verified_bytes=verified,
                           station=read_params(t, sy, 197, 1)[0],
                           settings_before=settings(t, sy), gpio_before=gpio(t))
                assert row['station'] in (1, 2)
                assert not any(row['gpio_before'][i] for i in (0, 1, 2, 3, 4, 5, 7))
                assert all(read_params(t, sy, a, 1)[0] == 0 for a in (1400, 1403, 1420, 1421))
                q['boards'].append(row)
                save()
        assert {r['station'] for r in q['boards']} == {1, 2}
        for row, (_, uid, target, _) in zip(q['boards'], BOARDS[1:]):
            with d.ConnectHelper.session_with_chosen_probe(
                    unique_id=uid, target_override=target,
                    options={'connect_mode': 'attach', 'resume_on_disconnect': False,
                             'frequency': 200000}) as ss:
                t = ss.target
                t.halt()
                debug = t.read32(0xE0042004)
                began = complete = False
                try:
                    t.write32(0xE0042004, debug | 0x300)
                    for label, address, size in (('flash', 0x08000000, 262144),
                                                  ('sram', 0x20000000, 49152)):
                        path = DAY / f'{row["board"]}_before_{label}.bin'
                        assert not path.exists()
                        raw = b''.join(bytes(t.read_memory_block8(a, min(4096, address + size - a)))
                                       for a in range(address, address + size, 4096))
                        path.write_bytes(raw)
                        row[label + '_backup'] = dict(file=path.name, sha256=d.sha(path))
                    save()
                    t.reset_and_halt()
                    t.write32(0xE0042004, t.read32(0xE0042004) | 0x300)
                    began = True
                    row['programming_started'] = d.now()
                    save()
                    d.FileProgrammer(ss, chip_erase='sector', trust_crc=False).program(str(IMAGE))
                    row.update(programmed=True, verified_bytes=d.verify(t, IMAGE),
                               image_sha256=d.sha(IMAGE))
                    complete = True
                    save()
                finally:
                    if complete:
                        t.write32(0xE0042004, debug)
                        t.reset()
                    elif not began:
                        t.write32(0xE0042004, debug)
                        t.resume()
                    else:
                        t.halt()
                        row['recovery_required'] = True
                        save()
            print('S05 FLASH VERIFIED', row['board'], 'station', row['station'], flush=True)
        time.sleep(16)
        sy = d.symbols(IMAGE.with_suffix('.axf'))
        for row, (_, uid, target, _) in zip(q['boards'], BOARDS[1:]):
            with d.ConnectHelper.session_with_chosen_probe(
                    unique_id=uid, target_override=target,
                    options={'connect_mode': 'attach', 'resume_on_disconnect': True,
                             'frequency': 200000}) as ss:
                t = ss.target
                row['final_verified_bytes'] = d.verify(t, IMAGE)
                row['settings_after'] = settings(t, sy)
                row['settings_differences'] = {a: [v, row['settings_after'][a]]
                                              for a, v in row['settings_before'].items()
                                              if row['settings_after'][a] != v}
                row['gpio_after'] = gpio(t)
                row['runtime'] = d.runtime(t, IMAGE.with_suffix('.axf'))
                assert not row['settings_differences'], row['settings_differences']
                assert not any(row['gpio_after'][i] for i in (0, 1, 2, 3, 4, 5, 7))
                assert row['runtime']['profile'] == 0
                save()
        c = d.client()
        try:
            q['after330'] = d.snap(c)
            assert c.read_holding_registers(1, 398, 1) == [0]
            assert c.read_holding_registers(1, 709, 1) == [0]
            assert c.read_holding_registers(1, 1300, 1) == [0]
        finally:
            c.close()
        q.update(passed=True, finished=d.now())
        save()
        manifest['flashed'] = True
        (PACKAGE / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), 'utf-8')
    except BaseException:
        q.update(error=traceback.format_exc(), finished=d.now())
        save()
        raise
    print('S05 DEPLOYMENT PASS: both316 readback verified;330 untouched; settings preserved', flush=True)


if __name__ == '__main__':
    main()
