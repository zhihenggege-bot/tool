"""Retain failed flash verification; independently verify before restarting330."""
import json
import struct
import time
import traceback
from build_all_comp_alarm_v1091_20261203 import OUT, DAY, inventory
import deploy_production_v1064_v1246_20261118 as d
from deploy_fan_clock_v1261_20261202 import BOARDS, gpio
from deploy_lp_reset_v1264_20261203 import words


def aligned_verify(t, image):
    m = d.parse_hex(image)
    for lo, hi in d.blocks_of(m):
        for a in range(lo, hi, 4096):
            n = min(4096, hi-a)
            start = a & ~3
            offset = a-start
            count = (offset+n+3)//4
            data = struct.pack('<'+'I'*count, *t.read_memory_block32(start, count))[offset:offset+n]
            assert data == bytes(m[a+i] for i in range(n)), hex(a)
    return len(m)


def main():
    path = DAY/'330恢复与最终烧录验收.json'
    assert not path.exists()
    initial = json.loads((DAY/'烧录记录.json').read_text('utf8'))
    q = dict(started=d.now(), passed=False, initial_failed_deployment='烧录记录.json',
        action='Read-only full-image re-verification before reboot; no additional erase/program', boards=[])
    def save(): path.write_text(json.dumps(q, ensure_ascii=False, indent=2), 'utf8')
    image = OUT/'PRODUCTION/PSC330_V10.91_PRODUCTION.hex'
    try:
        assert inventory() == json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'))['source_inventory']
        with d.ConnectHelper.session_with_chosen_probe(unique_id='50FF73067289515145451367', target_override='stm32f407ze',
                options={'connect_mode': 'attach', 'resume_on_disconnect': False, 'frequency': 200000}) as ss:
            t = ss.target
            q['halted_state_before'] = str(t.get_state())
            q['full_verify_byte_reads'] = [d.verify(t, image) for _ in range(2)]
            q['full_verify_aligned32'] = aligned_verify(t, image)
            save()
            t.reset()
            q['reset_after_verified_at'] = d.now()
            save()
        deadline = time.monotonic()+60
        while True:
            c = d.client()
            try:
                q['after330'] = {str(a): c.read_holding_registers(1, a, n) for a, n in
                    [(398, 1), (709, 2), (1298, 3), (2622, 18), (861, 1), (2598, 4)]}
            except Exception as error:
                q.setdefault('startup_communication_retries', []).append(dict(at=d.now(), error=str(error)))
                save()
                if time.monotonic() >= deadline: raise
                time.sleep(.5)
                continue
            finally: c.close()
            if q['after330']['2622'] == [330, 10, 91, 2026, 12, 3]+[316, 12, 66, 2026, 12, 3]*2 and q['after330']['861'] == [0]: break
            assert time.monotonic() < deadline, q['after330']
            time.sleep(.5)
        assert q['after330']['398'] == [0] and q['after330']['709'] == [0, 0]
        assert q['after330']['1298'] == [300, 0, 0]
        for name, uid, target in [('330', '50FF73067289515145451367', 'stm32f407ze')]+BOARDS:
            kind = '330' if name == '330' else '316'
            image = OUT/('PRODUCTION/PSC330_V10.91_PRODUCTION.hex' if kind == '330' else 'PRODUCTION/PSC316_V12.66_PRODUCTION.hex')
            before = next(r for r in initial['boards'] if r['name'] == name)
            sy = d.symbols(image.with_suffix('.axf'))
            with d.ConnectHelper.session_with_chosen_probe(unique_id=uid, target_override=target,
                    options={'connect_mode': 'attach', 'resume_on_disconnect': True, 'frequency': 200000}) as ss:
                t = ss.target
                row = dict(name=name, final_verified_bytes=aligned_verify(t, image), image_sha256=d.sha(image))
                current = words(t, sy, 1, 499)
                ignored = {1, 107, 115, 118, 119, 166, 167, 259, 373} if kind == '330' else {1, 150, 151, 163, 164}
                row['unexpected_settings_differences'] = {str(i+1): [a, b] for i, (a, b) in enumerate(zip(before['settings_before'], current)) if a != b and i+1 not in ignored}
                row['runtime_after'] = words(t, sy, 2602, 16)+words(t, sy, 2876, 8) if kind == '330' else words(t, sy, 1522, 6)+words(t, sy, 1602, 4)
                assert row['runtime_after'] == before['runtime_before'], row
                assert not row['unexpected_settings_differences'], row
                if kind == '330':
                    row['output'] = list(t.read_memory_block8(sy['output'], 24))
                    assert not any(row['output']), row
                else:
                    row['gpio'] = gpio(t)
                    row['faults'] = words(t, sy, 600, 28)
                    assert not any(row['gpio'][:6]+row['gpio'][7:8]) and not any(row['faults']), row
                q['boards'].append(row)
                save()
        q.update(passed=True, finished=d.now(),
            note='Initial mismatch was not reproduced in3 local reads,2 full byte reads or independent aligned32 full read. Original failure retained; transient read cause not established. Reboot occurred only after full agreement.')
        save()
        print('330 V10.91 VERIFIED RECOVERY PASS;ALL SETTINGS/RUNTIMES PRESERVED', flush=True)
    except BaseException:
        q.update(error=traceback.format_exc(), finished=d.now())
        save()
        raise


if __name__ == '__main__': main()
