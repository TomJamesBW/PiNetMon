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

ROOT = Path(__file__).resolve().parents[2]   # repository root (installer, services, tools)


class BootInstallTests(unittest.TestCase):
    def test_device_name_keyboard_persists_clears_and_cancels(self):
        from netmon.screens.keyboard import KeyboardScreen
        for size in ((480, 320), (320, 480)):
            with self.subTest(size=size), tempfile.TemporaryDirectory() as directory, \
                 patch.object(App, '_status_loop', lambda self: None), \
                 patch.object(SettingsScreen, 'bt_label', return_value='Auto (none found)'):
                path = str(Path(directory) / 'config.json')
                app = App(Config(path), D.HeadlessDisplay(size))
                screen = SettingsScreen(app)
                app.push(screen)
                screen.btns['name'].on_tap()
                keyboard = app.stack[-1]
                self.assertIsInstance(keyboard, KeyboardScreen)
                keyboard.value = '  Field Kit 01  '
                keyboard.ok()
                self.assertEqual(Config(path).get('device_name'), 'Field Kit 01')
                self.assertEqual(screen.btns['name'].sub, 'Field Kit 01')
                screen.edit_name()
                app.stack[-1].value = 'Unwanted change'
                app.stack[-1].cancel()
                self.assertEqual(Config(path).get('device_name'), 'Field Kit 01')
                screen.edit_name()
                app.stack[-1].clear()
                app.stack[-1].ok()
                self.assertEqual(Config(path).get('device_name'), '')
                self.assertEqual(screen.btns['name'].sub, 'not set')
                tiles = [button.rect for button in screen.btns.values()]
                for i, rect in enumerate(tiles):
                    self.assertTrue(pygame.Rect((0, app.hdr_h), (app.W, app.H-app.hdr_h)).contains(rect))
                    self.assertFalse(any(rect.colliderect(other) for other in tiles[i+1:]))
                app.render()

    def test_named_boot_fits_without_changing_other_screen_regions(self):
        for size in ((480, 320), (320, 480)):
            original = pygame.Surface(size)
            render_splash(original)
            w, h = size
            title_y = int(h * (0.62 if h > w else 0.60))
            band = pygame.Rect(22, title_y + 22, w - 44, 22)
            for name in ('Field Kit 01', 'W' * 80):
                named = pygame.Surface(size)
                render_splash(named, device_name=name)
                self.assertNotEqual(pygame.image.tostring(named, 'RGB'), pygame.image.tostring(original, 'RGB'))
                # Remove just the reserved caption band: everything else must match.
                named.fill((0, 0, 0), band)
                expected = original.copy()
                expected.fill((0, 0, 0), band)
                self.assertEqual(pygame.image.tostring(named, 'RGB'), pygame.image.tostring(expected, 'RGB'))
            blank = pygame.Surface(size)
            render_splash(blank, device_name='   ')
            self.assertEqual(pygame.image.tostring(blank, 'RGB'), pygame.image.tostring(original, 'RGB'))

    def test_boot_service_and_preview_read_saved_device_name(self):
        with tempfile.TemporaryDirectory() as directory:
            config = str(Path(directory) / 'config.json')
            cfg = Config(config)
            cfg.set('device_name', 'Field Kit 01')
            preview = str(Path(directory) / 'boot.png')
            self.assertEqual(splash_main(['--config', config, '--preview', preview, '--size', '480x320']), 0)
            expected = pygame.Surface((480, 320))
            render_splash(expected, device_name='Field Kit 01')
            self.assertEqual(pygame.image.tostring(pygame.image.load(preview), 'RGB'),
                             pygame.image.tostring(expected, 'RGB'))
            display = MagicMock()
            display.size = (480, 320)
            with patch.object(D, 'wait_framebuffer', return_value='/dev/fb1'), \
                 patch.object(D, 'FBDisplay', return_value=display), \
                 patch('netmon.splash.prepare_power_frames'):
                self.assertEqual(splash_main(['--config', config, '--wait', '0']), 0)
            self.assertEqual(pygame.image.tostring(display.show.call_args.args[0], 'RGB'),
                             pygame.image.tostring(expected, 'RGB'))

    def test_portrait_and_explicit_rotations(self):
        self.assertEqual(DEFAULTS['rotation'], 'landscape')
        self.assertEqual(D.resolve_rotation('landscape',(320,480)),90)
        self.assertEqual(D.resolve_rotation('landscape',(480,320)),0)
        self.assertEqual(D.resolve_rotation('portrait', (480,320)), 90)
        self.assertEqual(D.resolve_rotation('portrait', (320,480)), 0)
        for angle in (0,90,180,270):
            self.assertEqual(D.resolve_rotation(angle, (480,320)), angle)
        with self.assertRaises(ValueError): D.resolve_rotation(45, (480,320))
        # Settings opens the arrow picker rather than stepping blindly
        from netmon.screens.rotate import RotateScreen
        with patch('netmon.screens.rotate.RotateScreen') as picker:
            app = SimpleNamespace(push=MagicMock())
            SettingsScreen.rotate(SimpleNamespace(app=app))
            picker.assert_called_once_with(app)
            app.push.assert_called_once_with(picker.return_value)
        # Confirming saves the new angle with the calibration carried over, then restarts
        cfg = MagicMock(); cfg.get.return_value = [1, 0, 0, 0, 1, 0]
        app = SimpleNamespace(quit=MagicMock())
        RotateScreen.confirm(SimpleNamespace(choice='left', current=90, target=180, W=320, H=480,
                                             cfg=cfg, app=app))
        self.assertEqual(cfg.set.call_args_list[-1].args, ('rotation', 180))
        self.assertEqual(cfg.set.call_args_list[0].args[0], 'calibration')
        self.assertEqual(cfg.set.call_args_list[0].args[1], [0, -1, 480, 1, 0, 0])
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
        # Trixie's zram swap is RAM and stays active to the end; it must not block "safe".
        zram='Filename Type Size Used Priority\n/dev/zram0 partition 2097148 0 100\n'
        self.assertEqual(self.storage_check(ro,zram),0)
        self.assertNotEqual(self.storage_check(ro,zram+'/dev/sda2 partition 10 0 -2\n'),0)
        self.assertNotEqual(self.storage_check(''),0)
        self.assertNotEqual(self.storage_check('overlay / overlay rw 0 0\n'),0)

    def test_desktop_image_boots_to_console(self):
        # lightdm on the desktop image held up shutdown for minutes; the installer turns it off
        # and uninstall.sh turns it back on.
        install=(ROOT/'install.sh').read_text()
        self.assertIn('systemctl set-default multi-user.target', install)
        self.assertIn('/etc/netmon/desktop-disabled', install)
        self.assertLess(install.index('desktop-disabled'), install.index('systemctl enable netmon-console'))
        uninstall=(ROOT/'uninstall.sh').read_text()
        self.assertIn('/etc/netmon/desktop-disabled', uninstall)
        self.assertIn('systemctl set-default "$default"', uninstall)

    def installer_prefix(self):
        text=(ROOT/'install.sh').read_text().split('echo "==> Installing packages"')[0]
        return text.replace('set -euo pipefail','set -euo pipefail\nid() { echo 0; }')

    def installer_env(self, directory):
        return dict(os.environ, NETMON_DEVICE_FILE=str(Path(directory)/'device'), NETMON_APP_FILE=str(Path(directory)/'app'),
                    NETMON_DRIVER_CONF=str(Path(directory)/'netmon-ethernet.conf'))

    def run_installer(self, args, directory, extra=''):
        script=self.installer_prefix()+'\nprintf "PROFILE=%s DEVICE=%s APP=%s\\n" "$DRIVER_PROFILE" "$DEVICE" "$APP"\n'+extra
        return subprocess.run(['bash','-c',script,'install.sh']+args,capture_output=True,text=True,env=self.installer_env(directory))

    def test_installer_profile_options(self):
        with tempfile.TemporaryDirectory() as directory:
            for args,profile in [([], 'standard'),(['--drivers','extended'],'extended'),(['--drivers=standard'],'standard')]:
                result=self.run_installer(args,directory)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertNotIn('No such file',result.stderr)   # fresh unit: no device/app files yet
                self.assertIn('PROFILE='+profile,result.stdout)
            self.assertNotEqual(self.run_installer(['--drivers','bad'],directory).returncode,0)
            self.assertNotEqual(self.run_installer(['--app','java'],directory).returncode,0)
            # Unattended re-runs keep the recorded extended choice.
            (Path(directory)/'netmon-ethernet.conf').write_text('# Managed by PiNetMon: test\nasix\n')
            self.assertIn('PROFILE=extended',self.run_installer([],directory).stdout)

    def test_installer_menus_on_a_terminal(self):
        """Three numbered questions (device, app, drivers) and a confirmation; Enter keeps the current choice."""
        with tempfile.TemporaryDirectory() as directory:
            def interactive(keys,args=()):
                master,slave=os.openpty()
                try:
                    script=self.installer_prefix()+'\necho "PROFILE=$DRIVER_PROFILE DEVICE=$DEVICE APP=$APP"'
                    proc=subprocess.Popen(['bash','-c',script,'install.sh',*args],stdin=slave,stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE,text=True,env=self.installer_env(directory))
                    os.write(master,keys)
                    out,err=proc.communicate(timeout=10)
                    return proc.returncode,out,err
                finally:
                    os.close(master);os.close(slave)
            rc,out,err=interactive(b'2\n1\n2\n\n')
            self.assertEqual(rc,0,err)
            self.assertIn('Which hardware is this?',out)
            self.assertIn('Which version of PiNetMon?',out)
            self.assertIn('Ethernet driver support:',out)
            self.assertIn('PROFILE=extended DEVICE=pocketterm35 APP=python',out)
            (Path(directory)/'device').write_text('pocketterm35\n')
            rc,out,err=interactive(b'\n\n\n\n')                       # Enter keeps current choices
            self.assertIn('PROFILE=standard DEVICE=pocketterm35 APP=python',out)
            rc,out,err=interactive(b'1\n\n',['--device','standard','--app','python'])   # only drivers asked
            self.assertNotIn('Which hardware is this?',out)
            self.assertIn('PROFILE=standard DEVICE=standard APP=python',out)
            rc,out,err=interactive(b'\n\n\nn\n')                      # declined: nothing changes
            self.assertNotEqual(rc,0)
            self.assertIn('Nothing was changed',out)

    def test_native_app_needs_a_build_for_this_cpu(self):
        with tempfile.TemporaryDirectory() as directory:
            pkg=Path(directory)/'pkg'
            (pkg/'netmon').mkdir(parents=True)
            (pkg/'netmon'/'__init__.py').write_text('__version__ = "x"\n')
            install=pkg/'install.sh'
            text=self.installer_prefix()+'\necho "APP=$APP NATIVE=$NATIVE_SRC PY=$PY_SRC"\n'
            install.write_text(text)
            env=self.installer_env(directory)
            fake=Path(directory)/'bin'; fake.mkdir()
            (fake/'uname').write_text('#!/bin/sh\necho aarch64\n'); (fake/'uname').chmod(0o755)
            env['PATH']=str(fake)+':'+env['PATH']
            feed=Path(directory)/'feed'; feed.mkdir()
            # Default locations: this release's GitHub assets, then the mirror.
            (pkg/'VERSION').write_text('9.9\n')
            log=Path(directory)/'curl.log'
            (fake/'curl').write_text(f'#!/bin/sh\nfor a; do last="$a"; done\necho "$last" >> {log}\nexit 22\n'); (fake/'curl').chmod(0o755)
            defaults=subprocess.run(['bash',str(install),'--app','native'],capture_output=True,text=True,env=env)
            self.assertNotEqual(defaults.returncode,0)
            self.assertEqual(log.read_text().split(),[
                'https://github.com/TomJamesBW/PiNetMon/releases/download/v9.9/pinetmon-linux-arm64.tar.gz',
                'https://thevarietyshow.co.uk/PiNetMon/native/pinetmon-linux-arm64.tar.gz'])
            (fake/'curl').unlink(); (pkg/'VERSION').unlink()
            env['PINETMON_NATIVE_BASE']=feed.as_uri()
            missing=subprocess.run(['bash',str(install),'--app','native'],capture_output=True,text=True,env=env)
            self.assertNotEqual(missing.returncode,0)
            self.assertIn('No native build for linux-arm64 could be downloaded',missing.stdout)
            # Downloaded build: checksum checked, unpacked and used.
            built=Path(directory)/'built'/'pinetmon-linux-arm64'; built.mkdir(parents=True)
            (built/'pinetmon').write_text('#!/bin/sh\n'); (built/'VERSION').write_text('9.9\n')
            subprocess.run(['tar','-czf',str(feed/'pinetmon-linux-arm64.tar.gz'),'-C',str(built.parent),'pinetmon-linux-arm64'],check=True)
            (feed/'pinetmon-linux-arm64.tar.gz.sha256').write_text('0'*64+'  pinetmon-linux-arm64.tar.gz\n')
            bad=subprocess.run(['bash',str(install),'--app','native'],capture_output=True,text=True,env=env)
            self.assertNotEqual(bad.returncode,0); self.assertIn('Checksum mismatch',bad.stdout)
            digest=subprocess.run(['sha256sum',str(feed/'pinetmon-linux-arm64.tar.gz')],capture_output=True,text=True,check=True).stdout.split()[0]
            (feed/'pinetmon-linux-arm64.tar.gz.sha256').write_text(digest+'  pinetmon-linux-arm64.tar.gz\n')
            # A build of another version (release not published yet) is not installed.
            (pkg/'VERSION').write_text('9.8\n')
            older=subprocess.run(['bash',str(install),'--app','native'],capture_output=True,text=True,env=env)
            self.assertNotEqual(older.returncode,0)
            self.assertIn('That build is version 9.9, not 9.8',older.stdout)
            self.assertIn('Nothing was changed',older.stdout)
            (pkg/'VERSION').write_text('9.9\n')
            fetched=subprocess.run(['bash',str(install),'--app','native'],capture_output=True,text=True,env=env)
            self.assertEqual(fetched.returncode,0,fetched.stdout+fetched.stderr)
            self.assertIn('Checksum verified',fetched.stdout)
            self.assertRegex(fetched.stdout,r'APP=native NATIVE=/\S+/pinetmon-linux-arm64')
            build=pkg/'native'/'linux-arm64'; build.mkdir(parents=True)
            (build/'pinetmon').write_text('#!/bin/sh\n'); (build/'pinetmon').chmod(0o755)
            ok=subprocess.run(['bash',str(install),'--app','native'],capture_output=True,text=True,env=env)
            self.assertEqual(ok.returncode,0,ok.stdout+ok.stderr)
            self.assertIn(f'APP=native NATIVE={build}',ok.stdout)
            self.assertIn(f'PY={pkg/"netmon"}',ok.stdout)
            (Path(directory)/'app').write_text('native\n')              # kept on an unattended re-run
            again=subprocess.run(['bash',str(install)],capture_output=True,text=True,env=env)
            self.assertIn('APP=native',again.stdout)

    def test_native_download_with_unsafe_path_is_rejected(self):
        # A long listing after the bad entry: grep -q stops early, so a piped tar would be
        # killed by SIGPIPE and, under pipefail, the match would be lost.
        import io, tarfile
        with tempfile.TemporaryDirectory() as directory:
            pkg=Path(directory)/'pkg'
            (pkg/'netmon').mkdir(parents=True)
            (pkg/'netmon'/'__init__.py').write_text('__version__ = "x"\n')
            install=pkg/'install.sh'
            install.write_text(self.installer_prefix()+'\necho "APP=$APP NATIVE=$NATIVE_SRC"\n')
            env=self.installer_env(directory)
            fake=Path(directory)/'bin'; fake.mkdir()
            (fake/'uname').write_text('#!/bin/sh\necho aarch64\n'); (fake/'uname').chmod(0o755)
            import shutil
            if shutil.which('gtar'):          # macOS: GNU tar, as on the Pi (bsdtar ignores SIGPIPE)
                (fake/'tar').write_text(f'#!/bin/sh\nexec {shutil.which("gtar")} "$@"\n'); (fake/'tar').chmod(0o755)
            env['PATH']=str(fake)+':'+env['PATH']
            feed=Path(directory)/'feed'; feed.mkdir()
            env['PINETMON_NATIVE_BASE']=feed.as_uri()
            with tarfile.open(feed/'pinetmon-linux-arm64.tar.gz','w:gz') as tar:
                def add(name, data=b''):
                    info=tarfile.TarInfo(name); info.size=len(data); tar.addfile(info, io.BytesIO(data))
                add('../evil')
                for i in range(20000):
                    add(f'pinetmon-linux-arm64/padding/{i:05d}-' + 'x'*80)
                add('pinetmon-linux-arm64/pinetmon', b'#!/bin/sh\n')
            result=subprocess.run(['bash',str(install),'--app','native'],capture_output=True,text=True,env=env)
            self.assertIn('Unsafe paths in the download',result.stdout)
            self.assertNotEqual(result.returncode,0)

    def test_launcher_routes_each_service_to_the_chosen_app(self):
        text=(ROOT/'install.sh').read_text()
        launcher=text[text.index("cat > /usr/local/bin/netmon <<'EOF'\n")+len("cat > /usr/local/bin/netmon <<'EOF'\n"):]
        launcher=launcher[:launcher.index('\nEOF\n')]
        with tempfile.TemporaryDirectory() as directory:
            d=Path(directory)
            (d/'native').mkdir(); (d/'netmon').mkdir()
            (d/'native'/'pinetmon').write_text('#!/bin/sh\necho "native $*"\n'); (d/'native'/'pinetmon').chmod(0o755)
            (d/'python3').write_text('#!/bin/sh\necho "python $*"\n'); (d/'python3').chmod(0o755)
            script=(launcher.replace('/etc/netmon/app',str(d/'app')).replace('/opt/netmon/native',str(d/'native'))
                    .replace('/usr/bin/python3',str(d/'python3')).replace('cd /opt/netmon',f'cd {d}'))
            def run(app,*args):
                (d/'app').write_text(app+'\n')
                return subprocess.run(['sh','-c',script,'netmon',*args],capture_output=True,text=True).stdout.strip()
            self.assertEqual(run('native'),'native')
            self.assertEqual(run('native','--boot-splash'),'native --splash --wait 10')
            self.assertEqual(run('native','--console-watch'),'native --console-watch')
            self.assertEqual(run('python','--info'),'python -m netmon --info')
            self.assertEqual(run('python','--boot-splash'),'python -m netmon.splash --wait 10')
            self.assertEqual(run('python','--console-watch'),'python -m netmon.console --watch')
            self.assertEqual(run('python','--console-restore'),'python -m netmon.console --restore')
            self.assertEqual(run('python','--console-open'),'python -m netmon.console --open')
            self.assertEqual(run('native','--console-open'),'native --console-open')
            self.assertEqual(run(''),'python -m netmon')                     # units from before 2.0.0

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
        for name,command in (('netmon.service','/usr/local/bin/netmon\n'),('netmon-splash.service','/usr/local/bin/netmon --boot-splash'),
                             ('netmon-console.service','/usr/local/bin/netmon --console-watch')):
            self.assertIn('ExecStart='+command,(ROOT/name).read_text())
        install=(ROOT/'install.sh').read_text()
        self.assertIn('rotate=0',install)
        self.assertIn('systemctl enable netmon-splash',install)
        self.assertIn('system-shutdown/netmon-screen',install)


if __name__=='__main__':unittest.main()
