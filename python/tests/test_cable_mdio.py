"""Register-level safety, decoding and recovery checks; no physical MDIO is used."""
from types import SimpleNamespace
from unittest.mock import patch
import unittest
from netmon.tools import cable as C


class FakeMdio:
    def __init__(self, uid=C.PHY_ID, ctrl=0, fault=0x1234):
        self.regs={C.ID1:uid>>16,C.ID2:uid&65535,C.BMCR:0x1140,C.ADV:0x1e1,C.GIG:0x200,C.RDB_DATA:0}
        self.writes=[];self.ctrl=ctrl;self.fault=fault;self.closed=False;self.failed=False
        self.on_ctrl=None;self.error_read=None;self.fail_restore=None
    def read(self,r):
        return self.regs[r]
    def write(self,r,value):
        self.writes.append((r,value))
        if self.fail_restore==r and value==0x1e1:
            raise OSError('restore failed')
        self.regs[r]=value
    def write_exp(self,r,value):
        self.writes.append((r,value))
    def read_exp(self,r):
        if self.error_read==r:
            raise OSError('read failed')
        if r==C.CTRL:
            if self.on_ctrl:self.on_ctrl()
            return self.ctrl
        if r==C.FAULT:return self.fault
        return [0xffff,974,1948,2922][r-C.LENGTH]
    def close(self):self.closed=True


def pair(letter,status,distance=None):
    return dict(pair=letter,status=status,distance=distance,raw=0,code=0)


class CableVerdictTests(unittest.TestCase):
    def test_all_open_same_length_is_a_good_cable(self):
        v=C.verdict([pair('A','Open',2.5),pair('B','Open',2.4),pair('C','Open',2.6),pair('D','Open',2.5)])
        self.assertEqual(v['kind'],'pass')
        self.assertEqual(v['headline'],'All 4 pairs reach the far end')
        self.assertIn('2.6 m',v['detail'])
        self.assertEqual(set(n for n,_ in v['notes'].values()),{'Reaches end'})
    def test_one_short_open_is_a_break(self):
        v=C.verdict([pair('A','Open',25.0),pair('B','Open',11.2),pair('C','Open',24.6),pair('D','Open',25.1)])
        self.assertEqual(v['kind'],'fail')
        self.assertEqual(v['headline'],'Pair B break at 11.2 m')
        self.assertIn('others reach ≈ 25.1 m',v['detail'])
        self.assertEqual(v['notes']['B'],('Break','fail'))
        self.assertEqual(v['notes']['A'],('Reaches end','pass'))
    def test_short_runs_allow_half_a_metre(self):
        v=C.verdict([pair('A','Open',2.0),pair('B','Open',2.5),pair('C','Open',2.4),pair('D','Open',2.5)])
        self.assertEqual(v['kind'],'pass')
    def test_all_ok_means_terminated(self):
        v=C.verdict([pair(x,'OK') for x in 'ABCD'])
        self.assertEqual(v['kind'],'pass')
        self.assertIn('terminated',v['headline'])
    def test_open_beside_terminated_pairs_is_a_break(self):
        v=C.verdict([pair('A','OK'),pair('B','OK'),pair('C','Open',3.1),pair('D','OK')])
        self.assertEqual((v['kind'],v['headline']),('fail','Pair C break at 3.1 m'))
    def test_short_wins(self):
        v=C.verdict([pair('A','Open',5.0),pair('B','Short',1.5),pair('C','Open',5.0),pair('D','Cross-short',1.6)])
        self.assertEqual(v['headline'],'Pair B short at 1.5 m (+1 more)')
    def test_unknown_is_inconclusive(self):
        v=C.verdict([pair('A','Open',5.0),pair('B','Unknown'),pair('C','Open',5.0),pair('D','Open',5.0)])
        self.assertEqual(v['kind'],'warn')
        self.assertIsNone(C.verdict([]))


class CableMdioTests(unittest.TestCase):
    def job(self):
        j=SimpleNamespace(cancel=False,lines=[])
        j.emit=lambda t,c=None:j.lines.append((t,c))
        return j
    def run_phy(self,phy,job=None):
        job=job or self.job()
        with patch.object(C.time,'sleep'):
            C.run(job,'eth0',mdio_factory=lambda _:phy)
        return job
    def assert_restored(self,phy):
        self.assertEqual(phy.regs[C.ADV],0x1e1)
        self.assertEqual(phy.regs[C.GIG],0x200)
        self.assertEqual(phy.regs[C.BMCR],0x1340)
        self.assertEqual(phy.regs[C.RDB_DATA],0)
        self.assertTrue(phy.closed)
    def test_successful_faults_and_distance(self):
        phy=FakeMdio();j=self.run_phy(phy)
        self.assertEqual([p['status'] for p in j.pairs],['OK','Open','Short','Cross-short'])
        self.assertIsNone(j.pairs[0]['distance'])
        self.assertEqual(j.pairs[1]['distance'],10)
        self.assert_restored(phy)
    def test_invalid_reading_is_retried(self):
        phy=FakeMdio(fault=0x2222);reads=[C.INVALID,0];phy.ctrl=None
        phy.on_ctrl=lambda:setattr(phy,'ctrl',reads.pop(0) if reads else 0)
        j=self.run_phy(phy)
        self.assertEqual([p['status'] for p in j.pairs],['Open']*4)
        self.assertTrue(any('Attempt 1 of 3' in t for t,_ in j.lines))
        self.assertEqual(j.verdict['kind'],'fail')        # 0xffff on A has no distance; B..D differ
        self.assert_restored(phy)
    def test_invalid_every_time_gives_a_reason(self):
        phy=FakeMdio(ctrl=C.INVALID);j=self.run_phy(phy)
        self.assertEqual(j.pairs,[])
        self.assertEqual(sum('ECD ctrl' in t for t,_ in j.lines),C.ATTEMPTS)
        self.assertIn('unplug the far end',j.reason)
    def test_far_end_device_is_reported(self):
        phy=FakeMdio(ctrl=C.INVALID);j=self.job()
        with patch.object(C,'far_end_active',return_value=True),patch.object(C,'supported',return_value=True), \
             patch.object(C,'Mdio',return_value=phy),patch.object(C.N,'sh',return_value=(0,'[{"flags":["UP"]}]')), \
             patch.object(C.time,'sleep'):
            C.run(j,'eth0')
        self.assertTrue(j.far_end_live)
        self.assertIn('Unplug the cable from the switch',j.reason)
        self.assertTrue(any('device is connected at the far end' in t for t,_ in j.lines))
    def test_far_end_live_is_measured_once_then_link_recovered(self):
        phy=FakeMdio(ctrl=C.INVALID);j=self.job()
        with patch.object(C,'far_end_active',return_value=True),patch.object(C,'supported',return_value=True), \
             patch.object(C,'Mdio',return_value=phy),patch.object(C.N,'sh',return_value=(0,'[{"flags":["UP"]}]')), \
             patch.object(C.N,'ipv4_cidr',return_value='192.0.2.5/24'), \
             patch.object(C,'recover_link') as recover,patch.object(C.time,'sleep'):
            C.run(j,'eth0')
        self.assertEqual(sum('ECD ctrl' in t for t,_ in j.lines),1)
        self.assertFalse(any('Attempt 1' in t for t,_ in j.lines))
        recover.assert_called_once_with(j,'eth0','192.0.2.5/24')
        self.assert_restored(phy)
    def test_restore_read_back_mismatch_is_reported(self):
        phy=FakeMdio();real=phy.write
        def sticky(r,v):
            real(r,v)
            if r==C.ADV and v==0x1e1:phy.regs[C.ADV]=1
        phy.write=sticky
        j=self.run_phy(phy)
        self.assertIn('reg 0x04 is 0x0001, expected 0x01e1',j.restore_error)
    def test_wrong_phy_has_no_writes(self):
        phy=FakeMdio(uid=0x600d84a0);j=self.run_phy(phy)
        self.assertEqual(phy.writes,[])
        self.assertEqual(j.pairs,[])
        self.assertTrue(phy.closed)
    def test_usb_backend_rejected_before_mdio(self):
        with patch.object(C,'supported',return_value=False),patch.object(C,'Mdio') as accessor:
            C.run(self.job(),'eth1')
        accessor.assert_not_called()
    def test_invalid_data_never_uses_link_speed(self):
        phy=FakeMdio(ctrl=C.INVALID,fault=0x1111);j=self.run_phy(phy)
        self.assertEqual(j.pairs,[])
        self.assert_restored(phy)
    def test_busy_timeout_returns_no_pairs(self):
        phy=FakeMdio(ctrl=C.RUN|C.BUSY)
        clock=iter(range(0,1000,4))
        with patch.object(C.time,'monotonic',side_effect=lambda:next(clock)):
            j=self.run_phy(phy)
        self.assertEqual(j.pairs,[])
        self.assert_restored(phy)
    def test_cancellation_restores(self):
        phy=FakeMdio(ctrl=C.BUSY);j=self.job();phy.on_ctrl=lambda:setattr(j,'cancel',True)
        self.run_phy(phy,j)
        self.assertEqual(j.pairs,[])
        self.assert_restored(phy)
    def test_read_exception_restores(self):
        phy=FakeMdio();phy.error_read=C.FAULT;j=self.run_phy(phy)
        self.assertEqual(j.pairs,[])
        self.assert_restored(phy)
    def test_failed_restore_does_not_skip_remaining_registers(self):
        phy=FakeMdio();phy.fail_restore=C.ADV;j=self.run_phy(phy)
        self.assertIn('restore failed',j.restore_error)
        self.assertEqual(phy.regs[C.GIG],0x200)
        self.assertEqual(phy.regs[C.BMCR],0x1340)
        self.assertTrue(phy.closed)
    def test_zero_unknown_and_invalid_lengths(self):
        pairs=C.decode(0,0x2092,[0,0xffff,100,0xffff])
        self.assertEqual(pairs[0]['distance'],0)
        self.assertEqual(pairs[1]['status'],'Unknown')
        self.assertEqual(pairs[2]['status'],'Unknown')
        self.assertIsNone(pairs[3]['distance'])
    def test_calibration_and_invalid_nvp(self):
        self.assertEqual(C.decode(0,0x2222,[974]*4,76)[0]['distance'],11.0)
        for nvp in (0,100,float('nan')):
            with self.assertRaises(ValueError):C.decode(0,0x2222,[974]*4,nvp)
    def test_forced_mode_is_restored_without_enabling_autoneg(self):
        phy=FakeMdio();phy.regs[C.BMCR]=0x2100;self.run_phy(phy)
        self.assertEqual(phy.regs[C.BMCR],0x2100)
    def test_cancel_before_start_performs_no_io(self):
        phy=FakeMdio();j=self.job();j.cancel=True;self.run_phy(phy,j)
        self.assertEqual(phy.writes,[])
    def test_admin_down_is_restored_after_success(self):
        phy=FakeMdio();job=self.job()
        with patch.object(C,'supported',return_value=True),patch.object(C,'Mdio',return_value=phy), \
             patch.object(C,'far_end_active',return_value=False), \
             patch.object(C.N,'sh',side_effect=[(0,'[{"flags":[]}]'),(0,''),(0,'')]) as shell, \
             patch.object(C.time,'sleep'):
            C.run(job,'eth0')
        self.assertEqual(shell.call_args_list[-1].args[0],['ip','link','set','dev','eth0','down'])
        self.assert_restored(phy)
    def test_admin_down_restored_even_when_phy_identity_is_wrong(self):
        phy=FakeMdio(uid=0x12345678)
        with patch.object(C,'supported',return_value=True),patch.object(C,'Mdio',return_value=phy), \
             patch.object(C,'far_end_active',return_value=False), \
             patch.object(C.N,'sh',side_effect=[(0,'[{"flags":[]}]'),(0,''),(0,'')]) as shell:
            C.run(self.job(),'eth0')
        self.assertEqual(phy.writes,[])
        self.assertEqual(shell.call_args_list[-1].args[0][-1],'down')

    def test_lock_released_after_error(self):
        phy=FakeMdio();phy.error_read=C.FAULT;self.run_phy(phy)
        self.assertTrue(C._LOCK.acquire(False));C._LOCK.release()


class LinkRecoveryTests(unittest.TestCase):
    def job(self):
        j=SimpleNamespace(cancel=False,lines=[],summary='',link_note='',link_ok=True)
        j.emit=lambda t,c=None:j.lines.append((t,c))
        return j
    def test_address_returns_without_help(self):
        j=self.job();addr=iter(['','','192.0.2.5/24'])
        with patch.object(C,'_carrier',return_value=True),patch.object(C.N,'ipv4_cidr',side_effect=lambda _:next(addr)), \
             patch.object(C.N,'sh') as shell:
            C.recover_link(j,'eth0','192.0.2.5/24',sleep=lambda _:None)
        shell.assert_not_called()
        self.assertEqual((j.link_note,j.link_ok),('Link restored · 192.0.2.5/24',True))
    def test_network_service_is_asked_to_reconnect(self):
        j=self.job();calls=[]
        def cidr(_):
            calls.append(1);return '192.0.2.5/24' if len(calls)>C.KICK_AFTER*2+2 else ''
        with patch.object(C,'_carrier',return_value=True),patch.object(C.N,'ipv4_cidr',side_effect=cidr), \
             patch.object(C,'_reconnect_cmd',return_value=('NetworkManager',['nmcli','device','connect','eth0'])), \
             patch.object(C.N,'sh',return_value=(0,'')) as shell:
            C.recover_link(j,'eth0','192.0.2.5/24',sleep=lambda _:None)
        shell.assert_called_once()
        self.assertTrue(j.link_ok)
    def test_no_link_is_reported(self):
        j=self.job()
        with patch.object(C,'_carrier',return_value=False):
            C.recover_link(j,'eth0','192.0.2.5/24',sleep=lambda _:None)
        self.assertFalse(j.link_ok)
        self.assertIn('did not come back',j.link_note)
    def test_no_address_after_wait_is_reported(self):
        j=self.job()
        with patch.object(C,'_carrier',return_value=True),patch.object(C.N,'ipv4_cidr',return_value=''), \
             patch.object(C,'_reconnect_cmd',return_value=None):
            C.recover_link(j,'eth0','192.0.2.5/24',sleep=lambda _:None)
        self.assertEqual((j.link_note,j.link_ok),('Link restored · no IPv4 address yet',False))
    def test_no_address_before_means_no_dhcp_wait(self):
        j=self.job()
        with patch.object(C,'_carrier',return_value=True),patch.object(C.N,'ipv4_cidr') as cidr:
            C.recover_link(j,'eth0','',sleep=lambda _:None)
        cidr.assert_not_called()
        self.assertEqual(j.link_note,'Link restored')


if __name__=='__main__':unittest.main()
