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
        with patch.object(C.time,'monotonic',side_effect=[0,4]):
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
             patch.object(C.N,'sh',side_effect=[(0,'[{"flags":[]}]'),(0,''),(0,'')]) as shell, \
             patch.object(C.time,'sleep'):
            C.run(job,'eth0')
        self.assertEqual(shell.call_args_list[-1].args[0],['ip','link','set','dev','eth0','down'])
        self.assert_restored(phy)
    def test_admin_down_restored_even_when_phy_identity_is_wrong(self):
        phy=FakeMdio(uid=0x12345678)
        with patch.object(C,'supported',return_value=True),patch.object(C,'Mdio',return_value=phy), \
             patch.object(C.N,'sh',side_effect=[(0,'[{"flags":[]}]'),(0,''),(0,'')]) as shell:
            C.run(self.job(),'eth0')
        self.assertEqual(phy.writes,[])
        self.assertEqual(shell.call_args_list[-1].args[0][-1],'down')

    def test_lock_released_after_error(self):
        phy=FakeMdio();phy.error_read=C.FAULT;self.run_phy(phy)
        self.assertTrue(C._LOCK.acquire(False));C._LOCK.release()


if __name__=='__main__':unittest.main()
