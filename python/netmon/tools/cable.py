"""Experimental Pi 4 BCM54213PE ECD via MDIO, inspired by JackTrace (MIT).

Only the identified onboard PHY is writable. Invalid/busy data is never promoted
from link speed into a cable verdict. Distance is an estimate to a reflection.
See THIRD_PARTY_NOTICES.md for JackTrace attribution.
"""
import fcntl
import math
import os
import socket
import struct
import sys
import threading
import time
from .. import netutil as N, theme as T

PHY_ID = 0x600d84a2
BMCR, ID1, ID2, ADV, GIG = 0, 2, 3, 4, 9
EXP_DATA, EXP_SEL, RDB_ADDR, RDB_DATA = 0x15, 0x17, 0x1e, 0x1f
CTRL, FAULT, LENGTH = 0xfc0, 0xfc1, 0xfc2
RUN, BUSY, INVALID, METRES = 0x8000, 0x0800, 0x0008, 0x0400
_LOCK = threading.Lock()


class Mdio:
    def __init__(self, iface):
        self.iface = iface.encode()
        if not 0 < len(self.iface) <= 15:
            raise ValueError('Invalid interface name')
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            data = self._ioctl(0x8947, 0, 0, 0)
            self.phy = struct.unpack_from('=H', data, 16)[0]
        except Exception:
            self.sock.close()
            raise

    def _ioctl(self, command, phy, reg, value):
        data = self.iface.ljust(16, b'\0') + struct.pack('=HHHH', phy, reg, value, 0) + bytes(16)
        return fcntl.ioctl(self.sock.fileno(), command, data)

    def read(self, reg):
        return struct.unpack_from('=H', self._ioctl(0x8948, self.phy, reg, 0), 22)[0]

    def write(self, reg, value):
        self._ioctl(0x8949, self.phy, reg, value & 0xffff)

    def read_exp(self, reg):
        self.write(EXP_SEL, reg)
        return self.read(EXP_DATA)

    def write_exp(self, reg, value):
        self.write(EXP_SEL, reg)
        self.write(EXP_DATA, value)

    def close(self):
        self.sock.close()


def decode(ctrl, fault, lengths, nvp=69):
    if ctrl & (RUN | BUSY | INVALID | METRES):
        raise ValueError('Hardware returned busy, invalid or unexpected-unit data; unplug the far end and retry')
    nvp = float(nvp)
    if not math.isfinite(nvp) or not 55 <= nvp <= 85:
        raise ValueError('NVP must be 55–85%')
    codes = {1:'OK', 2:'Open', 3:'Short', 4:'Cross-short'}
    pairs = []
    ticks_per_m = 97.4 * 69.0 / nvp
    for i, raw in enumerate(lengths):
        code = (fault >> (12-4*i)) & 15
        status = codes.get(code, 'Unknown')
        distance = None
        if code in (2,3,4) and 0 <= raw < 35000:
            distance = round(raw/ticks_per_m, 1)
        pairs.append(dict(pair='ABCD'[i], status=status, distance=distance,
                          raw=raw, code=code))
    return pairs


ATTEMPTS = 3          # a busy/invalid reading is retried when nothing is plugged in at the far end
LINK_WAIT = 12        # seconds to wait for the link to come back after the test
ADDR_WAIT = 30        # seconds to wait for an IPv4 address once the link is back
KICK_AFTER = 8        # seconds without an address before asking the network service to reconnect


def verdict(pairs, far_end_live=False):
    """Plain-language result for four decoded pairs.

    An open pair reflects at the point the copper ends. All four open at about the same
    distance is a good cable with nothing terminating the far end; one open noticeably short of
    the others is a break at that point. Returns None without pairs, else a dict with kind
    (pass/fail/warn), headline, detail and per-pair notes {letter: (label, kind)}.
    """
    if not pairs:
        return None
    notes = {}
    by = {p['pair']: p for p in pairs}
    unknown = [p['pair'] for p in pairs if p['status'] == 'Unknown']
    shorts = [p for p in pairs if p['status'] in ('Short', 'Cross-short')]
    opens = [p for p in pairs if p['status'] == 'Open']
    oks = [p for p in pairs if p['status'] == 'OK']
    far = max((p['distance'] for p in opens if p['distance'] is not None), default=None)
    tolerance = max(0.5, 0.10 * far) if far is not None else 0
    breaks = []
    for p in opens:
        d = p['distance']
        if d is None:
            notes[p['pair']] = ('Open', 'warn')
        elif oks or d < far - tolerance:
            breaks.append(p)
            notes[p['pair']] = ('Break', 'fail')
        else:
            notes[p['pair']] = ('Reaches end', 'pass')
    for p in oks:
        notes[p['pair']] = ('Terminated', 'pass')
    for p in shorts:
        notes[p['pair']] = ('Short' if p['status'] == 'Short' else 'Cross-short', 'fail')
    for letter in unknown:
        notes[letter] = ('No reading', 'warn')
    where = lambda p: f" at {p['distance']:.1f} m" if p['distance'] is not None else ''
    if shorts:
        p = shorts[0]
        kind = 'short' if p['status'] == 'Short' else 'cross-short'
        others = f" (+{len(shorts) - 1} more)" if len(shorts) > 1 else ''
        return dict(kind='fail', headline=f"Pair {p['pair']} {kind}{where(p)}{others}",
                    detail='Wires touching or mis-terminated at that point; re-terminate or replace the cable.', notes=notes)
    if breaks:
        p = min(breaks, key=lambda b: b['distance'])
        rest = f"; others reach ≈ {far:.1f} m" if not oks and far is not None else ''
        others = f" (+{len(breaks) - 1} more)" if len(breaks) > 1 else ''
        return dict(kind='fail', headline=f"Pair {p['pair']} break{where(p)}{others}",
                    detail=f"Copper ends early on that pair{rest}.", notes=notes)
    if unknown:
        return dict(kind='warn', headline=f"No reading on pair{'s' if len(unknown) > 1 else ''} {', '.join(unknown)}",
                    detail='Retry with the far end unplugged.', notes=notes)
    if opens and len(opens) == len(pairs) and far is not None:
        detail = f"Cable ≈ {far:.1f} m · nothing terminating the far end"
        if far_end_live:
            detail += ' (a device was connected; unplug it if this is unexpected)'
        return dict(kind='pass', headline=f"All {len(pairs)} pairs reach the far end", detail=detail, notes=notes)
    if oks and len(oks) == len(pairs):
        return dict(kind='pass', headline=f"All {len(pairs)} pairs terminated at the far end",
                    detail='A device is connected. Unplug the far end to measure the length.', notes=notes)
    return dict(kind='warn', headline='Mixed result', detail='Retry with the far end unplugged.', notes=notes)


def far_end_active(iface):
    """True when the link was up before the test: a device is signalling at the far end."""
    return N.readf(f'/sys/class/net/{iface}/carrier') == '1'


def _carrier(iface):
    return N.readf(f'/sys/class/net/{iface}/carrier') == '1'


def _reconnect_cmd(iface):
    """Command that makes the network service bring the interface back now, or None."""
    from . import ipconfig
    be = ipconfig.backend()
    if be == 'nm':
        # Also clears NetworkManager's autoconnect block after repeated failures.
        return 'NetworkManager', ['nmcli', '--wait', '20', 'device', 'connect', iface]
    if be == 'dhcpcd':
        return 'dhcpcd', ['dhcpcd', '-n', iface]
    return None


def recover_link(job, iface, had_ipv4, sleep=None):
    """After the PHY is restored: wait for the link, then make sure the address comes back.

    The test drops the link for several seconds, long enough for NetworkManager or dhcpcd to
    remove the address. Each wait is counted in half-second steps, so tests can patch sleep.
    Sets job.link_note / job.link_ok for the screen.
    """
    sleep = sleep or time.sleep
    job.summary = 'Waiting for the link to return'
    job.link_note, job.link_ok = 'Waiting for the link to return…', None
    for _ in range(LINK_WAIT * 2):
        if job.cancel or _carrier(iface):
            break
        sleep(.5)
    if not _carrier(iface):
        job.link_note, job.link_ok = 'Link did not come back; check the cable and switch port', False
        job.emit(f'Link did not come back within {LINK_WAIT} s. Check the cable and the switch port.', T.WARN)
        return
    job.emit('Link is back.', T.DIM)
    if not had_ipv4:
        job.link_note, job.link_ok = 'Link restored', True
        return
    job.summary = 'Waiting for an IP address'
    kicked = False
    for step in range(ADDR_WAIT * 2):
        cidr = N.ipv4_cidr(iface)
        if cidr:
            job.link_note, job.link_ok = f'Link restored · {cidr}', True
            job.emit(f'IPv4 address back: {cidr}', T.GOOD)
            return
        if job.cancel:
            break
        if not kicked and step >= KICK_AFTER * 2:
            kicked = True
            cmd = _reconnect_cmd(iface)
            if cmd:
                job.emit(f'No address yet; asking {cmd[0]} to reconnect {iface}', T.DIM)
                rc, output = N.sh(cmd[1], 25)
                if rc:
                    job.emit(f'{cmd[0]}: {output.strip()[:120]}', T.WARN)
        sleep(.5)
    job.link_note, job.link_ok = 'Link restored · no IPv4 address yet', False
    job.emit(f'Link is up but no IPv4 address after {ADDR_WAIT} s. Check DHCP, and the switch port '
             '(spanning tree can hold a port for 30 s after it comes up).', T.WARN)


def supported(iface):
    details = N.iface_details(iface)
    model = N.readf('/proc/device-tree/model').rstrip('\0')
    return sys.platform.startswith('linux') and 'Raspberry Pi 4 Model B' in model and \
        details.get('driver') == 'bcmgenet'


def run(job, iface, nvp=69, mdio_factory=None):
    job.pairs = []
    job.summary = 'Preparing hardware'
    job.restore_error = ''
    job.reason = ''
    job.verdict = None
    job.far_end_live = False
    job.link_note = ''
    job.link_ok = True
    job.emit('Experimental Broadcom ECD. Link drops during testing; far end unplugged gives cleaner reflections.', T.WARN)
    if mdio_factory is None and not supported(iface):
        job.summary = 'Use the Pi 4 onboard Ethernet port'
        job.reason = 'Cable testing needs the Pi 4 onboard Ethernet port; USB adapters are not supported.'
        job.emit(job.summary + '; USB adapters are not supported by this backend.', T.WARN)
        return
    if not _LOCK.acquire(blocking=False):
        job.summary = 'Another cable test is finishing'
        job.reason = job.summary + '; try again in a moment.'
        job.emit(job.summary, T.WARN)
        return
    had_ipv4 = ''
    if mdio_factory is None and far_end_active(iface):
        job.far_end_live = True
        try:
            had_ipv4 = N.ipv4_cidr(iface)
        except Exception:
            had_ipv4 = ''
        job.emit('A device is connected at the far end. Its link signals disturb the measurement: '
                 'unplug the cable from the switch or device for reliable results.', T.WARN)
    mdio = None
    saved = {}
    legacy = None
    changed = False
    admin_changed = False
    try:
        if not math.isfinite(float(nvp)) or not 55 <= float(nvp) <= 85:
            raise ValueError('NVP must be 55–85%')
        if job.cancel:
            job.summary = 'Stopped'
            return
        if mdio_factory is None:
            # Restore the administrative state afterward, including on an early error.
            import json
            rc, output = N.sh(['ip','-j','link','show','dev',iface], 3)
            if rc:
                raise OSError(output)
            flags = json.loads(output)[0]['flags']
            if 'UP' not in flags:
                rc, output = N.sh(['ip','link','set','dev',iface,'up'], 3)
                if rc:
                    raise OSError(output)
                admin_changed = True
        mdio = (mdio_factory or Mdio)(iface)
        uid = (mdio.read(ID1) << 16) | mdio.read(ID2)
        job.emit(f'Interface {iface}; PHY 0x{uid:08x}', T.HEAD)
        if uid != PHY_ID:
            raise ValueError('PHY is not the supported BCM54213PE; no diagnostic registers written')
        # Read every recovery value before changing any PHY configuration.
        saved = {reg:mdio.read(reg) for reg in (BMCR, ADV, GIG)}
        if saved[BMCR] & 0x8000:
            raise ValueError('PHY is resetting; retry when ready')
        changed = True
        mdio.write(RDB_ADDR, 0x87)
        legacy = mdio.read(RDB_DATA)
        mdio.write(RDB_DATA, legacy | 0x8000)
        # Wake PHY, retain autonegotiation/full duplex/1G operating mode, suppress
        # capability advertisements during the measurement. No PHY-wide reset.
        mdio.write(BMCR, 0x1140)
        mdio.write(ADV, 1)
        mdio.write(GIG, 0)
        job.summary = 'Measuring four copper pairs'
        # Each attempt drops the link again; with a live far end the switch keeps disturbing the
        # reading, so retrying only adds link flaps. Retry only when the far end is unplugged.
        attempts = 1 if job.far_end_live else ATTEMPTS
        for attempt in range(1, attempts + 1):
            mdio.write_exp(CTRL, RUN | 0x1000)
            deadline = time.monotonic()+3
            time.sleep(.25)
            timed_out = False
            while True:
                if job.cancel:
                    job.summary = 'Stopped; restoring link'
                    return
                ctrl = mdio.read_exp(CTRL)
                if not ctrl & (RUN | BUSY):
                    break
                if time.monotonic() >= deadline:
                    timed_out = True
                    break
                time.sleep(.05)
            fault = mdio.read_exp(FAULT) if not timed_out else 0
            lengths = [mdio.read_exp(LENGTH+i) for i in range(4)] if not timed_out else []
            if not timed_out:
                job.emit(f'ECD ctrl=0x{ctrl:04x} fault=0x{fault:04x} lengths=' +
                         ','.join(f'0x{x:04x}' for x in lengths), T.HEAD)
            usable = not timed_out and not ctrl & (RUN | BUSY | INVALID | METRES)
            if usable or attempt == attempts:
                break
            why = 'did not finish' if timed_out else 'reading was invalid'
            job.emit(f'Attempt {attempt} of {attempts}: {why}; retrying', T.WARN)
            time.sleep(1)
        if timed_out:
            raise TimeoutError('TDR did not finish; no cable verdict available')
        job.pairs = decode(ctrl, fault, lengths, nvp)
        for pair in job.pairs:
            distance = 'not measured' if pair['distance'] is None else f"~{pair['distance']:.1f} m"
            job.emit(f"Pair {pair['pair']}: {pair['status']}; reflection {distance}",
                     T.GOOD if pair['status']=='OK' else T.WARN)
        job.summary = 'Measurement complete' if all(p['status']!='Unknown' for p in job.pairs) else 'Inconclusive pairs; see RAW'
        job.verdict = verdict(job.pairs, job.far_end_live)
        if job.verdict:
            job.emit(job.verdict['headline'] + '. ' + job.verdict['detail'],
                     T.GOOD if job.verdict['kind'] == 'pass' else T.BAD if job.verdict['kind'] == 'fail' else T.WARN)
    except (OSError, ValueError, TimeoutError, KeyError, IndexError) as error:
        job.summary = 'Inconclusive / unavailable'
        job.reason = str(error)
        if job.far_end_live and not isinstance(error, OSError):
            job.reason = 'No usable reading with a device connected at the far end. Unplug the cable from the switch and test again.'
        job.emit(str(error), T.WARN)
    finally:
        errors = []
        if mdio is not None:
            if changed:
                # Attempt every recovery write even if a preceding write fails.
                writes = [(EXP_SEL,0), (ADV,saved[ADV]), (GIG,saved[GIG])]
                if legacy is not None:
                    writes += [(RDB_ADDR,0x87),(RDB_DATA,legacy)]
                original = saved[BMCR]
                writes += [(BMCR, original | (0x200 if original & 0x1000 else 0))]
                for reg, value in writes:
                    try:
                        mdio.write(reg,value)
                    except OSError as error:
                        errors.append(f'reg 0x{reg:02x}: {error}')
                if not errors:
                    # Read back what was restored; reset and restart-autoneg bits self-clear.
                    expect = [(ADV, saved[ADV], 0xffff), (GIG, saved[GIG], 0xffff), (BMCR, original, ~0x8200 & 0xffff)]
                    for reg, value, mask in expect:
                        try:
                            got = mdio.read(reg)
                        except OSError as error:
                            errors.append(f'reg 0x{reg:02x} read-back: {error}')
                            continue
                        if got & mask != value & mask:
                            errors.append(f'reg 0x{reg:02x} is 0x{got:04x}, expected 0x{value & mask:04x}')
            try:
                mdio.close()
            except OSError as error:
                errors.append(str(error))
        if admin_changed:
            rc, output = N.sh(['ip','link','set','dev',iface,'down'], 3)
            if rc:
                errors.append(output)
        if errors:
            job.restore_error = '; '.join(errors)
            job.summary = 'Link recovery needs attention'
            job.emit('Recovery error: '+job.restore_error, T.BAD)
        elif changed:
            if job.cancel:
                job.summary = 'Stopped · link settings restored'
            job.emit('Original advertised capabilities and PHY mode restored (verified); link may take a few seconds to renegotiate.', T.DIM)
        if changed and not errors and job.far_end_live and not admin_changed and mdio_factory is None:
            try:
                recover_link(job, iface, had_ipv4)
            except Exception as error:
                job.emit(f'Link check failed: {error}', T.WARN)
        _LOCK.release()
