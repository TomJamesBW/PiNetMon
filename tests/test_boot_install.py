"""Offline checks for orientation, SPI splash, safe shutdown and driver installer branches."""
import os
import sys
import tempfile
import subprocess
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ['PYGAME_HIDE_SUPPORT_PROMPT'] = '1'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pygame
pygame.font.init()
from netmon import display as D
from netmon.config import DEFAULTS
from netmon.splash import render_splash, prepare_power_frames, main as splash_main
from netmon.screens.settings import SettingsScreen
from netmon.screens.power import PowerScreen
from netmon.app import App
from netmon.config import Config

ROOT = Path(__file__).resolve().parents[1]


class BootInstallTests(unittest.TestCase):
    def test_portrait_and_explicit_rotations(self):
        self.assertEqual(DEFAULTS['rotation'], 'landscape')
        self.assertEqual(D.resolve_rotation('landscape',(320,480)),90)
        self.assertEqual(D.resolve_rotation('landscape',(480,320)),0)
        self.assertEqual(D.resolve_rotation('portrait', (480,320)), 90)
        self.assertEqual(D.resolve_rotation('portrait', (320,480)), 0)
        for angle in (0,90,180,270):
            self.assertEqual(D.resolve_rotation(angle, (480,320)), angle)
        with self.assertRaises(ValueError): D.resolve_rotation(45, (480,320))
        cfg = MagicMock(); cfg.get.return_value = 'portrait'
        app = SimpleNamespace(display=SimpleNamespace(rotation=90), quit=MagicMock())
        SettingsScreen.rotate(SimpleNamespace(cfg=cfg, app=app))
        self.assertEqual(cfg.set.call_args_list[0].args, ('rotation',180))
        app.quit.assert_called_once_with(3)

    def test_spi_selection_does_not_use_hdmi(self):
        with patch.object(D, 'list_framebuffers', return_value=[('/dev/fb0','vc4drmfb',480,320)]):
            self.assertIsNone(D.find_framebuffer(lcd_only=True))
            self.assertEqual(D.find_framebuffer(), '/dev/fb0')
        with patch.object(D, 'list_framebuffers', return_value=[('/dev/fb0','vc4drmfb',1920,1080),('/dev/fb1','fb_ili9486',320,480)]):
            self.assertEqual(D.find_framebuffer(lcd_only=True), '/dev/fb1')

    def test_waits_for_late_spi_and_honours_override(self):
        with patch.object(D, 'find_framebuffer', side_effect=[None,None,'/dev/fb1']), \
             patch.object(D.os.path, 'exists', return_value=True), \
             patch.object(D.time, 'sleep'):
            self.assertEqual(D.wait_framebuffer(timeout=10, lcd_only=True), '/dev/fb1')
        with patch.object(D, 'find_framebuffer', return_value=None), patch.object(D.os.path, 'exists', return_value=True):
            self.assertEqual(D.wait_framebuffer('/dev/fb2', timeout=0), '/dev/fb2')
            self.assertIsNone(D.wait_framebuffer(timeout=0, lcd_only=True))

    def test_raw_frame_layout_and_handover(self):
        fb = D.FBDisplay.__new__(D.FBDisplay)
        fb.rotation, fb.size = 90, (320,480)
        fb.fbw, fb.fbh, fb.Bpp, fb.bpp = 480,320,2,16
        fb.roff, fb.goff, fb.boff = 11,5,0
        fb.base, fb.stride, fb.last = 16,968,'unchanged'
        surf = pygame.Surface(fb.size); surf.fill((255,0,0))
        data = fb.frame_bytes(surf)
        self.assertEqual(len(data),16+968*319+960)
        self.assertEqual(data[16:18],b'\x00\xf8')
        self.assertEqual(data[16+960:16+968],b'\0'*8)
        self.assertEqual(fb.last,'unchanged')
        fb.mm, fb.fd, fb._console = MagicMock(),77,MagicMock()
        mm = fb.mm
        with patch.object(D.os,'close') as close:
            fb.close(restore_console=False)
            close.assert_called_once_with(77)
        mm.close.assert_called_once(); fb._console.assert_not_called()

    def test_power_frames_and_splash_skip(self):
        with tempfile.TemporaryDirectory() as directory:
            display = SimpleNamespace(size=(320,480),dev='/dev/fb1',frame_bytes=lambda surface:b'rawframe')
            prepare_power_frames(display,directory)
            self.assertEqual((Path(directory)/'framebuffer').read_text(),'/dev/fb1\n')
            self.assertEqual((Path(directory)/'shutdown.fb').read_bytes(),b'rawframe')
            self.assertEqual((Path(directory)/'restart.fb').read_bytes(),b'rawframe')
        with patch.object(D,'wait_framebuffer',return_value=None), patch.object(D,'FBDisplay') as display:
            self.assertEqual(splash_main(['--wait','0']),0)
            display.assert_not_called()
        images=[]
        for state in ('boot','restart','stopping','safe'):
            surf=pygame.Surface((320,480));render_splash(surf,state)
            images.append(pygame.image.tostring(surf,'RGB'))
        self.assertEqual(len(set(images)),4)

    def storage_check(self,mounts,swaps='Filename Type Size Used Priority\n'):
        hook=(ROOT/'tools/netmon-shutdown').read_text().split('\ncase "$1" in')[0]
        with tempfile.TemporaryDirectory() as directory:
            m=Path(directory)/'mounts';m.write_text(mounts)
            w=Path(directory)/'swaps';w.write_text(swaps)
            return subprocess.run(['sh','-c',hook+'\nstorage_ready "$1" "$2"','hook',str(m),str(w)]).returncode

    def test_safe_shutdown_gate(self):
        ro='/dev/root / ext4 ro,relatime 0 0\ntmpfs /run tmpfs rw,nosuid 0 0\n'
        self.assertEqual(self.storage_check(ro),0)
        self.assertNotEqual(self.storage_check(ro.replace('ext4 ro,','ext4 rw,')),0)
        self.assertNotEqual(self.storage_check(ro+'/dev/sda1 /media/usb exfat rw 0 0\n'),0)
        self.assertNotEqual(self.storage_check(ro,'Filename Type Size Used Priority\n/swapfile file 10 0 -2\n'),0)
        self.assertNotEqual(self.storage_check(''),0)
        self.assertNotEqual(self.storage_check('overlay / overlay rw 0 0\n'),0)

    def installer_prefix(self):
        text=(ROOT/'install.sh').read_text().split('echo "==> Installing packages"')[0]
        return text.replace('set -euo pipefail','set -euo pipefail\nid() { echo 0; }')

    def test_installer_profile_options(self):
        for args,profile in [([], 'standard'),(['--drivers','extended'],'extended'),(['--drivers=standard'],'standard')]:
            script=self.installer_prefix()+'\nprintf "PROFILE=%s\\n" "$DRIVER_PROFILE"\n'
            result=subprocess.run(['bash','-c',script,'install.sh']+args,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertIn('PROFILE='+profile,result.stdout)
        result=subprocess.run(['bash','-c',self.installer_prefix(),'install.sh','--drivers','bad'],capture_output=True,text=True)
        self.assertNotEqual(result.returncode,0)
        master,slave=os.openpty()
        try:
            proc=subprocess.Popen(['bash','-c',self.installer_prefix()+'\necho "PROFILE=$DRIVER_PROFILE"','install.sh'],stdin=slave,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            os.write(master,b'2\n')
            out,err=proc.communicate(timeout=5)
            self.assertEqual(proc.returncode,0,err)
            self.assertIn('PROFILE=extended',out)
        finally:
            os.close(master);os.close(slave)

    def test_extended_module_setup_reports_missing_and_preserves_custom_files(self):
        text=(ROOT/'install.sh').read_text()
        block=text[text.index('# Extended support'):text.index('# Raspberry Pi OS ships')]
        with tempfile.TemporaryDirectory() as directory:
            block=block.replace('/etc/modules-load.d',directory)
            log=Path(directory)/'commands'
            stubs='''
set -euo pipefail
uname() { echo test-kernel; }
apt-cache() { return 0; }
apt-get() { echo "apt $*" >> "$COMMAND_LOG"; }
depmod() { return 0; }
modprobe() { echo "modprobe $1" >> "$COMMAND_LOG"; [ "$1" != aqc111 ]; }
'''
            env=dict(os.environ,COMMAND_LOG=str(log),DRIVER_PROFILE='extended')
            result=subprocess.run(['bash','-c',stubs+block],env=env,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            conf=Path(directory)/'netmon-ethernet.conf'
            enabled=conf.read_text().splitlines()
            self.assertIn('smsc75xx',enabled)
            self.assertIn('cdc_mbim',enabled)
            self.assertNotIn('aqc111',enabled)
            self.assertIn('not enabled: aqc111',result.stdout)
            self.assertIn('linux-modules-extra-test-kernel',log.read_text())
            env['DRIVER_PROFILE']='standard'
            result=subprocess.run(['bash','-c',stubs+block],env=env,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr);self.assertFalse(conf.exists())
            conf.write_text('# administrator file\nasix\n')
            subprocess.run(['bash','-c',stubs+block],env=env,check=True,capture_output=True)
            self.assertEqual(conf.read_text(),'# administrator file\nasix\n')

    def test_power_command_failure_is_recoverable(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(App,'_status_loop',lambda self:None):
            app=App(Config(str(Path(directory)/'config.json')),D.HeadlessDisplay((320,480)))
            screen=PowerScreen(app,'halt')
            job=SimpleNamespace()
            with patch('netmon.screens.power.N.sh',return_value=(1,'Request denied')) as request:
                screen.request(job)
                request.assert_called_once_with(['systemctl','--no-block','poweroff'],8)
            app.power_action='halt'
            self.assertTrue(screen.update());self.assertIsNone(app.power_action)
            self.assertTrue(screen.b_back.visible)
            surf=pygame.Surface((320,480));screen.draw(surf)

    def test_service_and_installer_wiring(self):
        splash=(ROOT/'netmon-splash.service').read_text()
        self.assertIn('DefaultDependencies=no',splash)
        self.assertIn('Before=sysinit.target netmon.service',splash)
        self.assertIn('Type=oneshot',splash)
        self.assertIn('WantedBy=sysinit.target',splash)
        self.assertIn('netmon-splash.service',(ROOT/'netmon.service').read_text())
        install=(ROOT/'install.sh').read_text()
        self.assertIn('rotate=0',install)
        self.assertIn('systemctl enable netmon-splash',install)
        self.assertIn('system-shutdown/netmon-screen',install)


if __name__=='__main__':unittest.main()
