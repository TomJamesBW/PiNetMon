"""Wi-Fi connection lifecycle and credential non-disclosure, without real radios."""
import copy
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ["SDL_VIDEODRIVER"]="dummy"
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"]="1"
import pygame
pygame.font.init()
from netmon import netutil as N, reports as R, theme as T
from netmon.app import App
from netmon.config import Config
from netmon.display import HeadlessDisplay
from netmon.screens.autotest import ProfileScreen, AutoTestScreen, remember_wifi_password, wifi_password
from netmon.screens.base import Screen
from netmon.screens.keyboard import KeyboardScreen
from netmon.tools import autotest as A, autowifi as W, diagnostics as D

SECRET="Synthetic-Secret-For-Tests-Only!"


def profile():
    return dict(A.PROFILES[2],wifi_ssid="Example Wi-Fi",checks=["wifi_connect","link","address"])


def job():
    j=SimpleNamespace(cancel=False,results=[],lines=[])
    j.emit=lambda text,colour=None:j.lines.append((text,colour))
    j.report=R.new_report("Example site","24","Field Kit",dict(name="wlan0"),"Wi-Fi")
    return j


def backend(states):
    b=Mock()
    b.active="/active/test"
    b.scan.return_value=([dict(ssid="Example Wi-Fi",signal_percent=75,path="/ap/1",
                              bssid="00:11:22:33:44:55",frequency_mhz=5180)],True)
    b.status.side_effect=states
    b.cleanup.return_value=(True,"Previous connection restored")
    b.on_target.return_value=True
    return b


class WifiSessionTests(unittest.TestCase):
    def session(self,b,j=None):
        j=j or job()
        session=W.WifiSession(j,"wlan0",profile(),SECRET,A.record)
        with patch.object(W,"NMBackend",return_value=b),patch.object(W.time,"sleep"), \
             patch.object(W.W,"link",return_value=dict(bssid="00:11:22:33:44:55",signal=-52,channel=36)), \
             patch.object(N,"ipv4_cidr",return_value="192.0.2.10/24"):
            connected=session.connect()
        return session,j,connected

    def assert_no_secret(self,j):
        self.assertNotIn(SECRET,json.dumps(j.report))
        self.assertNotIn(SECRET,str(j.lines))
        with tempfile.TemporaryDirectory() as directory:
            R.save_report(directory,j.report)
            for path in Path(directory).rglob("*"):
                if path.is_file():self.assertNotIn(SECRET,path.read_text())

    def test_visibility_authentication_timing_and_addressing_are_distinct(self):
        b=backend([dict(active="/active/test",state=70,reason=0),dict(active="/active/test",state=100,reason=0)])
        session,j,connected=self.session(b)
        self.assertTrue(connected)
        checks={c["name"]:c for c in j.report["checks"]}
        self.assertEqual(checks["Wi-Fi authentication"]["status"],"pass")
        self.assertEqual(checks["Wi-Fi SSID visibility"]["value"],"Visible")
        self.assertEqual(checks["Wi-Fi time to connect"]["metrics"]["signal_dbm"],-52)
        self.assertIn("authentication_seconds",checks["Wi-Fi authentication"]["metrics"])
        self.assertEqual(checks["Wi-Fi IPv4 configuration"]["value"],"192.0.2.10/24")
        self.assertIsNone(session.password)
        session.cleanup();b.cleanup.assert_called_once()
        self.assert_no_secret(j)

    def test_authentication_failure_does_not_claim_password_is_definitely_wrong(self):
        b=backend([dict(active="/active/test",state=60,reason=0),dict(active="/active/test",state=120,reason=7)])
        session,j,connected=self.session(b)
        self.assertFalse(connected)
        auth=next(c for c in j.report["checks"] if c["name"]=="Wi-Fi authentication")
        self.assertEqual(auth["status"],"fail")
        self.assertIn("not proof",auth["detail"])
        session.cleanup()
        self.assert_no_secret(j)

    def test_dhcp_failure_after_authentication_is_not_an_auth_failure(self):
        b=backend([dict(active="/active/test",state=70,reason=0),dict(active="/active/test",state=120,reason=17)])
        session,j,connected=self.session(b)
        self.assertFalse(connected)
        checks={c["name"]:c for c in j.report["checks"]}
        self.assertEqual(checks["Wi-Fi authentication"]["status"],"pass")
        self.assertEqual(checks["Wi-Fi IPv4 configuration"]["status"],"fail")
        session.cleanup()
        self.assert_no_secret(j)

    def test_preexisting_connection_cannot_be_mistaken_for_target_success(self):
        b=backend([dict(active="/active/old",state=100,reason=0),dict(active="/",state=120,reason=53)])
        _,j,connected=self.session(b)
        self.assertFalse(connected)
        self.assertFalse(any(c["name"]=="Wi-Fi authentication" and c["status"]=="pass" for c in j.report["checks"]))

    def test_backend_errors_containing_password_are_never_logged(self):
        b=backend([]);b.activate.side_effect=RuntimeError("Failed setting psk="+SECRET)
        session,j,connected=self.session(b)
        self.assertFalse(connected)
        b.cleanup.side_effect=RuntimeError("cleanup "+SECRET)
        session.cleanup()
        self.assert_no_secret(j)
        self.assertTrue(any(c["name"]=="Wi-Fi recovery" and c["status"]=="warning" for c in j.report["checks"]))

    def test_cancellation_after_scan_does_not_activate_and_still_cleans_up(self):
        j=job();b=backend([])
        def scan(_):
            j.cancel=True
            return [],False
        b.scan.side_effect=scan
        session=W.WifiSession(j,"wlan0",profile(),SECRET,A.record)
        with patch.object(W,"NMBackend",return_value=b),self.assertRaises(D.Cancelled):
            session.connect()
        b.activate.assert_not_called()
        session.cleanup()
        b.cleanup.assert_called_once()
        self.assertIsNone(session.password)
        self.assert_no_secret(j)

    def test_cached_visibility_is_not_presented_as_a_fresh_scan(self):
        b=backend([dict(active="/active/test",state=100,reason=0)])
        b.scan.return_value=(b.scan.return_value[0],False)
        _,j,connected=self.session(b)
        self.assertTrue(connected)
        self.assertEqual(j.report["checks"][0]["status"],"unknown")

    def test_open_network_reports_association_without_claiming_password_auth(self):
        j=job();b=backend([dict(active="/active/test",state=100,reason=0)])
        p=dict(profile(),wifi_security="open")
        session=W.WifiSession(j,"wlan0",p,None,A.record)
        with patch.object(W,"NMBackend",return_value=b),patch.object(W.W,"link",return_value={}), \
             patch.object(N,"ipv4_cidr",return_value="192.0.2.10/24"):
            self.assertTrue(session.connect())
        self.assertIn("no password authentication",j.report["checks"][1]["value"])


class BackendTests(unittest.TestCase):
    def backend(self):
        b=W.NMBackend.__new__(W.NMBackend)
        b.dbus=SimpleNamespace(Dictionary=lambda value,**_:dict(value),Boolean=bool,ByteArray=bytes,
                              UInt32=int,Int32=int,Int64=int,ObjectPath=str,Interface=lambda *args:Mock())
        b.iface="wlan0";b.manager=Mock();b.device="/device/1";b.device_props=Mock()
        b.bus=Mock();b.connection="/settings/temp";b.active="/active/temp"
        b.previous_active="/active/old";b.previous_connection="/settings/old"
        b.properties=Mock()
        return b

    def test_activation_is_volatile_client_bound_and_has_no_secret_shell_command(self):
        b=self.backend();captured={}
        def activate(settings,device,ap,options,**kwargs):
            captured.update(settings=copy.deepcopy(settings),options=dict(options))
            return "/settings/new","/active/new",{}
        b.manager.AddAndActivateConnection2.side_effect=activate
        with patch.object(N,"sh",side_effect=AssertionError("No shell secrets")):
            b.activate("Example Wi-Fi",SECRET,"wpa-psk",False,"/ap/1")
        self.assertEqual(captured["options"],{"persist":"volatile","bind-activation":"dbus-client"})
        self.assertEqual(captured["settings"]["802-11-wireless-security"]["psk"],SECRET)
        self.assertFalse(captured["settings"]["connection"]["autoconnect"])
        b.device_props.Set.assert_not_called()
        self.assertNotIn(SECRET,str(vars(b)))

    def test_cleanup_restores_previous_connection_and_closes_private_bus(self):
        b=self.backend()
        b.status=Mock(side_effect=[dict(active="/active/temp"),dict(active="/active/restored",state=100)])
        b.properties.return_value.Get.return_value="/settings/temp"
        b.manager.ActivateConnection.return_value="/active/restored"
        ok,message=b.cleanup()
        self.assertTrue(ok)
        b.manager.DeactivateConnection.assert_called_once_with("/active/temp",timeout=5)
        b.manager.ActivateConnection.assert_called_once_with("/settings/old","/device/1","/",timeout=5)
        b.bus.close.assert_called_once()

    def test_cleanup_preserves_a_manual_external_connection_change(self):
        b=self.backend();b.status=Mock(return_value=dict(active="/active/manual"))
        b.properties.return_value.Get.return_value="/settings/manual"
        ok,message=b.cleanup()
        self.assertFalse(ok)
        self.assertIn("left in place",message)
        b.manager.ActivateConnection.assert_not_called()
        b.manager.DeactivateConnection.assert_not_called()
        b.bus.close.assert_called_once()


class CredentialTests(unittest.TestCase):
    def app(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        with patch.object(App,"_status_loop",lambda self:None):
            return App(Config(str(Path(temporary.name)/"config.json")),HeadlessDisplay((480,320)))

    def test_profile_and_report_never_serialize_credential_fields(self):
        app=self.app();app.push(Screen(app))
        editor=ProfileScreen(app,profile());app.push(editor)
        remember_wifi_password(app,editor.profile,SECRET)
        self.assertEqual(wifi_password(app,editor.profile),SECRET)
        self.assertNotIn(SECRET,str(editor.list.items))
        editor.save()
        self.assertNotIn(SECRET,Path(app.cfg.path).read_text())
        p=A.validate_profile(dict(profile(),password=SECRET,psk=SECRET,wifi_password=SECRET))
        self.assertFalse({"password","psk","wifi_password"} & p.keys())
        report=job().report;report["profile_settings"]=dict(profile(),password=SECRET)
        with self.assertRaisesRegex(ValueError,"Credential"):
            R.validate_report(report)

    def test_password_keyboard_masks_rendering_preserves_spaces_and_clears_on_close(self):
        app=self.app();app.push(Screen(app));done=Mock()
        keyboard=KeyboardScreen(app,"Password"," "+SECRET+" ",done,allow_empty=True,secret=True)
        app.push(keyboard)
        real=T.font(20,mono=True);rendered=[]
        wrapper=SimpleNamespace(size=real.size,render=lambda value,*args:(rendered.append(value),real.render(value,*args))[1])
        with patch.object(T,"font",return_value=wrapper):
            keyboard.draw_body(pygame.Surface((480,320)))
        self.assertTrue(rendered)
        self.assertFalse(any(SECRET in line for line in rendered))
        keyboard.ok()
        done.assert_called_once_with(" "+SECRET+" ")
        self.assertEqual(keyboard.value,"")

    def test_password_validation_and_wifi_adapter_gate(self):
        p=profile()
        for password in (None,"short"):
            with self.assertRaises(ValueError):A.validate_wifi_password(p,password)
        A.validate_wifi_password(p,SECRET)
        A.validate_wifi_password(dict(p,wifi_security="open"),None)
        app=self.app();app.cfg.set("autotest_site","Lab")
        p.update(id="custom-wifi")
        app.cfg.set("autotest_profiles",[p],save=False);app.cfg.set("autotest_profile",p["id"])
        app.cfg.set("autotest_interface","eth0")
        with patch.object(N,"list_ifaces",return_value=[dict(name="eth0",label="Ethernet",kind="ethernet")]), \
             patch.object(N,"ThreadJob") as launch:
            setup=AutoTestScreen(app);app.push(setup);setup.start()
        launch.assert_not_called()
        self.assertIn("Wi-Fi test adapter",setup.message)

    def test_profile_password_entry_is_staged_until_save_and_cancel_discards_it(self):
        app=self.app();app.push(Screen(app))
        editor=ProfileScreen(app,profile());app.push(editor)
        editor.select(dict(key="wifi_password"))
        keyboard=app.stack[-1]
        self.assertIsInstance(keyboard,KeyboardScreen)
        self.assertTrue(keyboard.secret)
        keyboard.value=SECRET;keyboard.ok()
        self.assertIsNone(wifi_password(app,editor.profile))
        editor.go_back()
        self.assertIsNone(editor.pending_password)
        self.assertIsNone(wifi_password(app,editor.profile))

    def test_saving_profile_keeps_password_only_in_session_memory(self):
        app=self.app();app.push(Screen(app))
        editor=ProfileScreen(app,profile());app.push(editor)
        editor.select(dict(key="wifi_password"))
        app.stack[-1].value=SECRET;app.stack[-1].ok()
        saved_id=editor.profile["id"]
        editor.save()
        saved=next(p for p in A.profiles(app.cfg) if p["id"]==saved_id)
        self.assertEqual(wifi_password(app,saved),SECRET)
        self.assertNotIn(SECRET,Path(app.cfg.path).read_text())


class WifiRunnerTests(unittest.TestCase):
    def run_wifi(self,b,j=None):
        j=j or job()
        with patch.object(W,"NMBackend",return_value=b),patch.object(W.time,"sleep"), \
             patch.object(W.W,"link",return_value=dict(bssid="00:11:22:33:44:55",signal=-52,channel=36)), \
             patch.object(A,"clock_synced",return_value=True),patch.object(A,"counters",return_value={}), \
             patch.object(N,"link_info",return_value=dict(exists=True,carrier=True,wireless=True,speed=None)), \
             patch.object(N,"ipv4_cidr",return_value="192.0.2.10/24"), \
             patch.object(N,"default_gateway",return_value="192.0.2.1"), \
             patch.object(A,"resolver",return_value="192.0.2.53"):
            A.run(j,"wlan0",dict(kind="wifi",label="Wi-Fi"),profile(),dict(site="Lab"),wifi_password=SECRET)
        return j

    def test_full_run_exports_only_results_and_restores_connection(self):
        b=backend([dict(active="/active/test",state=70,reason=0),dict(active="/active/test",state=100,reason=0)])
        j=self.run_wifi(b)
        self.assertEqual(j.report["status"],"pass")
        self.assertEqual(j.report["adapter"]["requested_ssid"],"Example Wi-Fi")
        self.assertTrue(j.report["adapter"]["wifi_target_ready"])
        b.cleanup.assert_called_once()
        with tempfile.TemporaryDirectory() as directory:
            R.save_report(directory,j.report)
            for file in Path(directory).rglob("*"):
                if file.is_file():self.assertNotIn(SECRET,file.read_text())
        self.assertNotIn(SECRET,str(j.lines))

    def test_failed_connection_never_tests_or_reports_previous_network_address(self):
        b=backend([dict(active="/active/test",state=120,reason=7)])
        j=self.run_wifi(b)
        self.assertEqual(j.report["status"],"fail")
        self.assertIsNone(j.report["adapter"]["ipv4"])
        self.assertIsNone(j.report["adapter"]["gateway"])
        self.assertTrue(all(c["status"]=="skipped" for c in j.report["checks"] if c["name"] in ("Link","IPv4 addressing")))
        b.cleanup.assert_called_once()

    def test_lost_connection_skips_following_probes(self):
        b=backend([dict(active="/active/test",state=100,reason=0)])
        b.on_target.return_value=False
        j=self.run_wifi(b)
        self.assertEqual(j.report["status"],"fail")
        self.assertTrue(any("lost" in str(c["value"]) for c in j.report["checks"]))
        self.assertFalse(any(c["name"]=="Link" and c["status"]=="pass" for c in j.report["checks"]))


if __name__=="__main__":
    unittest.main()
