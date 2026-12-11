"""Sequential aligned-word SWD capture for three boards; no worker threads/writes.

Keeps the prior Bench API. Reads each probe in turn, records reconnects and gaps.
Only attach/read; hardware remains running and all commands use normal Modbus.
"""
import json
import struct
import threading
import time

import online_safety_outdoor_20261201 as s


class SerialBoard:
    def __init__(self, info, path):
        self.info = info
        self.name, self.uid, self.target, _ = info
        self.indoor = self.name == '330'
        self.image = s.IMAGES / (s.IMAGE_NAMES['330' if self.indoor else '316'] + '.hex')
        self.sy = s.Firmware(self.image.with_suffix('.axf')).symbols
        self.ss = None
        self.lock = threading.RLock()
        self.stream = path.open('x', encoding='utf-8', buffering=1)
        self.reconnects = []
        self._last = None
        self._error = None
        self.adc = None
        self.rx_off = False
        self.connect()
        self.verified = s.d.verify(self.t, self.image)
        self.u = 0 if self.indoor else self.t.read16(self.sy['Parameter'][0] + 394)
        self.table = []
        self.cal = []

    def connect(self):
        self.ss = s.d.ConnectHelper.session_with_chosen_probe(
            unique_id=self.uid, target_override=self.target,
            options={'connect_mode': 'attach', 'resume_on_disconnect': True, 'frequency': 200000})
        self.ss.open()
        self.t = self.ss.target

    def memory(self, address, count):
        start = address & ~3
        length = (address - start + count + 3) // 4
        raw = struct.pack('<'+'I'*length, *self.t.read_memory_block32(start, length))
        return raw[address-start:address-start+count]

    def snapshot(self):
        began = time.monotonic()
        count = 1400 if self.indoor else 1580
        raw = self.memory(self.sy['Parameter'][0], count * 2)
        ps = {str(i): v for i, v in enumerate(struct.unpack('<'+'h'*count, raw))}
        def var(name):
            address, size = self.sy[name]
            return self.memory(address, size)
        ai = var('AI')
        z = dict(at=s.d.now(), t=time.monotonic(), unit=self.u, parameters=ps,
                 AI=list(struct.unpack('<'+'h'*(len(ai)//2), ai)),
                 sensor_status=list(var('SensorStatus')), output=list(var('output')),
                 DA=list(struct.unpack('<'+'H'*(self.sy['DA'][1]//2), var('DA'))),
                 symbols={}, requested_ntc={}, requested_adc=None,
                 method='sequential aligned-word SWD reads; no target data writes',
                 acquisition_source='physical inputs', reconnect_count=len(self.reconnects))
        for name in ('Systick_1ms', 'CompRunTime', 'CompStopTime', 'PSC316DefrostState',
                     'PSC316DefrostOffTick', 'PSC316DefrostOffTiming',
                     'IndoorSensorPartialStopFlag', 'PSC316DefrostOwner', 'UnitCommErr'):
            if name in self.sy:
                value = var(name)
                z['symbols'][name] = dict(size=len(value), bytes=list(value))
        if not self.indoor:
            pb = self.t.read32(0x40010c0c)
            pd = self.t.read32(0x4001140c)
            z['gpio'] = [(pb >> (12+i)) & 1 for i in range(4)] + [(pd >> (8+i)) & 1 for i in range(4)]
            z['gpio_observed_at'] = s.d.now()
            z['gpio_observed_t'] = time.monotonic()
        tick = var('Systick_1ms')
        z['symbols']['Systick_1ms'] = dict(size=len(tick), bytes=list(tick))
        z['at'] = s.d.now()
        z['t'] = time.monotonic()
        z['capture_duration_s'] = time.monotonic() - began
        z['previous_sample_gap_s'] = z['t'] - self._last['t'] if self._last else None
        return z

    @property
    def last(self):
        if self._last is not None and time.monotonic() - self._last['t'] < .3:
            return self._last
        for attempt in range(3):
            try:
                z = self.snapshot()
                self.stream.write(json.dumps(z, separators=(',', ':')) + '\n')
                self._last = z
                self._error = None
                return z
            except Exception as ex:
                event = dict(at=s.d.now(), error=repr(ex), attempt=attempt + 1)
                self.reconnects.append(event)
                self.stream.write(json.dumps(dict(probe_reconnect=event)) + '\n')
                try:
                    self.ss.close()
                except Exception:
                    pass
                try:
                    self.connect()
                except Exception as reconnect:
                    event['reconnect_error'] = repr(reconnect)
        self._error = 'Probe capture failed after3 attempts; see reconnect log'
        raise RuntimeError(self._error)

    @property
    def error(self):
        return self._error

    def p(self, address, count=1):
        row = self.last
        values = [row['parameters'][str(address+i)] for i in range(count)]
        return values[0] if count == 1 else values

    def temp(self, changes):
        raise AssertionError('Sequential physical-input capture does not allow SWD stimuli')

    def close(self):
        try:
            self.ss.close()
        finally:
            self.stream.close()
