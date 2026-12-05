"""AutoTest network isolation, cancellation, report durability and offline USB lifecycle."""
import copy
import json
import os
from pathlib import Path
import re
import socket
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
import pygame
pygame.font.init()
from netmon import reports as R
from netmon import netutil as N
from netmon.app import App
from netmon.config import Config
from netmon.display import HeadlessDisplay
from netmon.screens.autotest import AutoTestScreen, AutoTestResultsScreen, ProfileScreen, ReportLibraryScreen, finish_autotest_jobs
from netmon.screens.base import Screen
from netmon.storage import EJECTED_PATHS
from netmon.tools import autotest as A, capture as C, diagnostics as D


def job():
    j = SimpleNamespace(cancel=False, lines=[])
    j.emit = lambda line, colour=None: j.lines.append((line, colour))
    return j


def example():
    report = R.new_report("Test site", "Desk 24", "Field Kit", dict(name="eth1",label="USB Ethernet"),"Quick")
    report.update(status="pass",clock_synchronised=True)
    report["checks"] = [dict(name="Link",status="pass",value="1000 Mb/s",detail="Full duplex")]
    return report


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        EJECTED_PATHS.clear()
        self.addCleanup(EJECTED_PATHS.clear)

    def embedded(self, root=None):
        html = ((root or self.root)/"reportreader.html").read_text()
        return json.loads(re.search(r'<script id="embedded-reports" type="application/json">(.*?)</script>',html,re.S)[1])

    def test_json_export_reader_refresh_and_idempotent_retry(self):
        report = example()
        path = R.save_report(self.root, report)
        self.assertEqual(json.loads(path.read_text()),report)
        self.assertEqual(self.embedded()["reports"],[report])
        self.assertEqual(path.stat().st_mode & 0o777,0o644)
        self.assertEqual(R.save_report(self.root,report),path)
        self.assertEqual(len(list((self.root/R.REPORT_DIR).glob("*.json"))),1)
        report["site"] = "Changed"
        with self.assertRaises(ValueError):
            R.save_report(self.root,report)
        conflict = copy.deepcopy(example())
        conflict.update(id=report["id"],started_at=report["started_at"],site="Test site")
        conflict["notes"] = "Different contents with the same original filename"
        with self.assertRaises(ValueError):
            R.save_report(self.root,conflict)

    def test_old_reader_is_replaced_without_changing_reports_or_other_files(self):
        report = example()
        path = R.save_report(self.root,report)
        before = path.read_bytes()
        (self.root/"reportreader.html").write_text("Old reader")
        (self.root/"unrelated.txt").write_text("Keep this")
        R.refresh_reader(self.root)
        self.assertIn("PiNetMon · Report Reader",(self.root/"reportreader.html").read_text())
        self.assertEqual(path.read_bytes(),before)
        self.assertEqual((self.root/"unrelated.txt").read_text(),"Keep this")

    def test_hostile_report_text_cannot_break_out_of_embedded_json(self):
        report = example()
        report["notes"] = '</script><img src=x onerror="alert(1)">'
        R.save_report(self.root,report)
        html = (self.root/"reportreader.html").read_text()
        self.assertNotIn(report["notes"],html)
        self.assertEqual(self.embedded()["reports"][0]["notes"],report["notes"])
        self.assertNotIn("innerHTML",html)
        self.assertNotIn("fetch(",html)

    def test_bad_and_oversized_reports_are_not_embedded_and_are_not_deleted(self):
        directory=self.root/R.REPORT_DIR;directory.mkdir(parents=True)
        bad=directory/"bad.json";bad.write_text("{not json")
        big=directory/"big.json";big.write_bytes(b"x"*(R.MAX_REPORT_BYTES+1))
        R.refresh_reader(self.root)
        self.assertEqual(self.embedded()["reports"],[])
        self.assertEqual(len(self.embedded()["warnings"]),2)
        self.assertTrue(bad.exists() and big.exists())

    def test_snapshot_limit_is_visible_and_preserves_all_original_reports(self):
        R.save_report(self.root,example())
        R.save_report(self.root,example())
        with patch.object(R,"MAX_EMBEDDED_REPORTS",1):
            R.refresh_reader(self.root)
        self.assertEqual(len(self.embedded()["reports"]),1)
        self.assertTrue(self.embedded()["warnings"])
        self.assertEqual(len(list((self.root/R.REPORT_DIR).glob("*.json"))),2)

    def test_reader_write_failure_keeps_new_json_for_retry(self):
        with patch.object(R,"refresh_reader",side_effect=OSError("USB removed")):
            with self.assertRaises(R.ReaderUpdateError) as error:
                R.save_report(self.root,example())
        self.assertTrue(Path(error.exception.saved_path).exists())
        self.assertFalse(list(self.root.rglob(".pinetmon-*")))

    def test_report_directory_symlink_cannot_write_outside_selected_drive(self):
        outside=self.root/"outside";outside.mkdir()
        stick=self.root/"stick";stick.mkdir()
        (stick/"PiNetMon").symlink_to(outside,target_is_directory=True)
        with self.assertRaises(OSError):
            R.save_report(stick,example())
        self.assertEqual(list(outside.iterdir()),[])

    def test_rejects_invalid_schema_and_nonfinite_metrics(self):
        for report in (dict(example(),schema_version=2),dict(example(),duration_seconds=float("nan"))):
            with self.assertRaises(ValueError):
                R.save_report(self.root,report)

    def part(self,mount=None):
        return dict(path="/dev/sdz1",label="TEST",fstype="exfat",size=1000000000,mountpoint=mount)

    def test_private_mount_is_unmounted_on_write_failure(self):
        part=self.part()
        with patch.object(C,"usb_partitions",return_value=[part]),patch.object(R,"PRIVATE_MOUNTS",self.root), \
             patch.object(R.N,"sh",return_value=(0,"")) as command:
            with self.assertRaisesRegex(OSError,"write error"):
                with R.usb_volume(part):
                    raise OSError("write error")
        self.assertEqual(command.call_args_list[0].args[0][0],"mount")
        self.assertEqual(command.call_args_list[-1].args[0],["umount",str(self.root/"sdz1")])

    def test_existing_mount_is_not_unmounted_by_report_export(self):
        part=self.part(str(self.root))
        with patch.object(C,"usb_partitions",return_value=[part]),patch.object(R.N,"sh") as command:
            with R.usb_volume(part) as mounted:
                self.assertEqual(mounted,self.root)
        command.assert_not_called()

    def test_stale_private_report_mount_is_recovered_and_unmounted(self):
        private=self.root/"report-usb";mount=private/"sdz1";mount.mkdir(parents=True)
        part=self.part(str(mount))
        with patch.object(C,"usb_partitions",return_value=[part]),patch.object(R,"PRIVATE_MOUNTS",private), \
             patch.object(R.N,"sh",return_value=(0,"")) as command:
            with R.usb_volume(part) as mounted:self.assertEqual(mounted,mount)
        command.assert_called_once_with(["umount",str(mount)],10)

    def test_watcher_refreshes_once_per_insertion_and_respects_eject(self):
        part=self.part(str(self.root));watcher=R.USBReaderWatcher()
        with patch.object(C,"usb_partitions",return_value=[part]) as devices, \
             patch.object(R,"refresh_reader") as refresh:
            watcher.poll();watcher.poll()
            self.assertEqual(refresh.call_count,1)
            devices.return_value=[];watcher.poll()
            devices.return_value=[part];watcher.poll()
            self.assertEqual(refresh.call_count,2)
            EJECTED_PATHS.add(part["path"]);watcher.seen.clear();watcher.poll()
            self.assertEqual(refresh.call_count,2)
            devices.return_value=[];watcher.poll()
            self.assertNotIn(part["path"],EJECTED_PATHS)

    def test_watcher_does_not_touch_capture_owned_mount(self):
        with patch.object(C,"usb_partitions",return_value=[self.part(C.MOUNT_POINT)]), \
             patch.object(R,"refresh_reader") as refresh:
            R.USBReaderWatcher().poll()
        refresh.assert_not_called()


class AutoTestRunnerTests(unittest.TestCase):
    def run_profile(self,p,info=None,**metadata):
        j=job()
        info=info or dict(exists=True,carrier=True,speed=1000,duplex="full",wireless=False)
        with patch.object(A,"clock_synced",return_value=True),patch.object(A,"counters",return_value={}), \
             patch.object(A.N,"link_info",return_value=info),patch.object(A.N,"ipv4_cidr",return_value="192.0.2.10/24"), \
             patch.object(A.N,"default_gateway",return_value="192.0.2.1") as gateway, \
             patch.object(A,"resolver",return_value="192.0.2.53"):
            A.run(j,"eth1",dict(label="USB Ethernet"),p,dict(site="Lab",**metadata))
            gateway.assert_called_once_with("eth1")
        R.validate_report(j.report)
        return j

    def test_resolver_reads_multiple_dns_servers_from_one_nmcli_line(self):
        p=dict(A.PROFILES[0],dns_server="")
        with patch.object(A.N,"have",return_value=True), \
             patch.object(A.N,"sh",return_value=(0,"192.0.2.53 | 198.51.100.53\n")), \
             patch.object(A.N,"dns_servers",side_effect=AssertionError("fallback not expected")):
            self.assertEqual(A.resolver("eth0",p),"192.0.2.53")

    def test_resolver_reads_single_server_and_skips_loopback(self):
        p=dict(A.PROFILES[0],dns_server="")
        for output,expected in (("192.0.2.53\n","192.0.2.53"),("127.0.0.53 | 192.0.2.54","192.0.2.54"),("",None)):
            with patch.object(A.N,"have",return_value=True),patch.object(A.N,"sh",return_value=(0,output)), \
                 patch.object(A.N,"dns_servers",return_value=[]):
                self.assertEqual(A.resolver("eth0",p),expected)

    def test_mismatched_link_and_subnet_fail(self):
        p=dict(A.PROFILES[0],checks=["link","address"],speed=2500,subnet="10.1.0.0/16")
        j=self.run_profile(p)
        self.assertEqual(j.report["status"],"fail")
        self.assertEqual(j.report["adapter"]["name"],"eth1")
        self.assertEqual([c["status"] for c in j.report["checks"][:2]],["fail","fail"])

    def test_missing_link_skips_remaining_checks_without_a_false_pass(self):
        p=dict(A.PROFILES[0],checks=["link","dns","https"])
        with patch.object(A,"dns_query") as query,patch.object(D,"command") as command:
            j=self.run_profile(p,info=dict(exists=True,carrier=False))
        query.assert_not_called();command.assert_not_called()
        self.assertEqual(j.report["status"],"fail")
        self.assertEqual([c["status"] for c in j.report["checks"]],["fail","skipped","skipped"])

    def test_wifi_only_switch_check_is_not_a_passing_test(self):
        j=self.run_profile(dict(A.PROFILES[0],checks=["switch"]),
                           info=dict(exists=True,carrier=True,wireless=True))
        self.assertEqual(j.report["status"],"unknown")

    def test_dns_and_https_share_pinned_answer_on_selected_interface(self):
        p=dict(A.PROFILES[0],checks=["dns","https"])
        with patch.object(A,"dns_query",return_value=(["198.51.100.5"],2.5)) as query, \
             patch.object(D,"command",return_value=(0,"403")) as command:
            j=self.run_profile(p)
        self.assertEqual(j.report["status"],"pass")
        query.assert_called_once()
        self.assertEqual(query.call_args.args[1:5],("eth1",ipaddress_ip("192.0.2.10"),"192.0.2.53","example.com"))
        args=command.call_args.args[1]
        self.assertEqual(args[args.index("--interface")+1],"eth1")
        self.assertIn("example.com:443:198.51.100.5",args)
        self.assertIn("--noproxy",args)
        self.assertNotIn("-k",args)

    def test_cancellation_creates_valid_partial_report(self):
        j=job();j.cancel=True
        with patch.object(A,"clock_synced",return_value=False),patch.object(A,"counters",return_value={}), \
             patch.object(A.N,"link_info",return_value=dict(carrier=True)), \
             patch.object(A.N,"ipv4_cidr",return_value=""),patch.object(A.N,"default_gateway",return_value=None), \
             patch.object(A,"resolver",return_value=None):
            A.run(j,"eth1",{},A.PROFILES[0],dict(site="Lab"))
        R.validate_report(j.report)
        self.assertEqual(j.report["status"],"cancelled")
        self.assertTrue(all(c["status"]=="skipped" for c in j.report["checks"]))

    def test_dns_socket_binds_device_and_source_address(self):
        with patch.object(A.socket,"socket") as constructor:
            sock=A.bound_socket("eth1","192.0.2.10",socket.SOCK_DGRAM)
        sock.setsockopt.assert_called_once_with(socket.SOL_SOCKET,getattr(socket,"SO_BINDTODEVICE",25),b"eth1\0")
        sock.bind.assert_called_once_with(("192.0.2.10",0))

    def test_dns_parser_checks_id_and_compressed_answer(self):
        question=b"\x07example\x03com\0\0\1\0\1"
        reply=struct.pack("!6H",123,0x8180,1,1,0,0)+question+b"\xc0\x0c"+struct.pack("!HHIH",1,1,60,4)+socket.inet_aton("192.0.2.4")
        self.assertEqual(A.parse_dns(reply,123),["192.0.2.4"])
        with self.assertRaises(ValueError):A.parse_dns(reply,124)
        with self.assertRaises((ValueError,struct.error)):A.parse_dns(reply[:-3],123)

    def test_child_is_stopped_when_user_cancels(self):
        j=job();j.cancel=True;child=Mock();child.is_alive.return_value=True
        with self.assertRaises(D.Cancelled):A.wait_child(j,child,3)
        child.stop.assert_called_once()
        child.join.assert_called_once_with(2)

    def test_profile_validation_rejects_invalid_targets_ranges_and_tests(self):
        for changes in (dict(speed=-1),dict(subnet="wrong"),dict(vlan="4095"),dict(hostname="-k"),
                        dict(checks=[]),dict(checks=["format-disk"]),dict(ping_count=999)):
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                A.validate_profile(dict(A.PROFILES[0],**changes))

    def test_tagged_vlans_are_reported_without_cdp_or_lldp(self):
        j=job();j.report=example();j.results=[]
        sniffer=SimpleNamespace(lldp={},cdp={},vlans={20:3,30:1,0:2},frames=6,error=None)
        with patch.object(A,"Sniffer",return_value=sniffer),patch.object(A,"wait_child"), \
             patch.object(A.P,"lldpd_neighbors",return_value=[]):
            A.switch_check(j,"eth1",dict(A.PROFILES[1],vlan=10))
        checks={c["name"]:c for c in j.report["checks"]}
        self.assertEqual(checks["Advertised VLAN"]["status"],"unknown")
        self.assertEqual(checks["Tagged VLANs observed"]["tagged_vlans"],[20,30])
        self.assertEqual(checks["Tagged VLANs observed"]["value"],"20, 30")
        self.assertEqual(checks["Tagged VLANs observed"]["status"],"pass")

    def run_tagged_profile(self,vlan,vlans,untagged,frames=10):
        j=job();j.report=example();j.results=[]
        sniffer=SimpleNamespace(lldp={},cdp={},vlans=vlans,untagged=untagged,frames=frames,error=None)
        with patch.object(A,"Sniffer",return_value=sniffer),patch.object(A,"wait_child"), \
             patch.object(A.P,"lldpd_neighbors",return_value=[]):
            A.switch_check(j,"eth1",A.validate_profile(dict(A.PROFILES[1],vlan=vlan,vlan_source="tagged")))
        return {c["name"]:c for c in j.report["checks"]}

    def test_tagged_vlan_source_accepts_untagged_native_vlan_1(self):
        checks=self.run_tagged_profile(1,{},untagged=40)
        self.assertEqual(checks["Advertised VLAN"]["status"],"skipped")
        self.assertEqual(checks["Expected VLAN (tagged traffic)"]["status"],"pass")
        self.assertEqual(checks["Tagged VLANs observed"]["status"],"pass")
        self.assertFalse(any(c["status"]=="unknown" for c in checks.values() if c["name"]!="Switch / port"))

    def test_tagged_vlan_source_matches_observed_tag_and_flags_missing_one(self):
        self.assertEqual(self.run_tagged_profile(20,{20:5,30:2},untagged=3)["Expected VLAN (tagged traffic)"]["status"],"pass")
        self.assertEqual(self.run_tagged_profile(40,{20:5},untagged=3)["Expected VLAN (tagged traffic)"]["status"],"warning")
        self.assertEqual(self.run_tagged_profile(1,{},untagged=0,frames=0)["Expected VLAN (tagged traffic)"]["status"],"unknown")

    def test_vlan_source_is_validated_and_defaults_to_advertised(self):
        self.assertEqual(A.validate_profile(A.PROFILES[1])["vlan_source"],"advertised")
        with self.assertRaises(ValueError):
            A.validate_profile(dict(A.PROFILES[1],vlan_source="guess"))

    def test_no_tagged_traffic_is_inconclusive(self):
        j=job();j.report=example();j.results=[]
        sniffer=SimpleNamespace(lldp={},cdp={},vlans={},frames=2,error=None)
        with patch.object(A,"Sniffer",return_value=sniffer),patch.object(A,"wait_child"), \
             patch.object(A.P,"lldpd_neighbors",return_value=[]):
            A.switch_check(j,"eth1",A.PROFILES[1])
        tagged=j.report["checks"][-1]
        self.assertEqual(tagged["status"],"unknown")
        self.assertEqual(tagged["value"],"Not observed")

    def test_qinq_records_both_tags_without_double_counting_auxiliary_tag(self):
        sniffer=A.Sniffer("eth1")
        frame=(bytes.fromhex("ffffffffffff001122334455")+
               struct.pack("!HHHHH",0x88a8,100,0x8100,20,0x0800)+bytes(20))
        sniffer.handle(frame,vlan=100)
        self.assertEqual(sniffer.vlans,{100:1,20:1})
        self.assertEqual(sniffer.frames,1)
        self.assertEqual(sniffer.untagged,0)


def ipaddress_ip(value):
    import ipaddress
    return ipaddress.IPv4Address(value)


class AutoTestUiTests(unittest.TestCase):
    def app(self,size):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        with patch.object(App,"_status_loop",lambda self:None):
            app=App(Config(str(Path(temporary.name)/"config.json")),HeadlessDisplay(size))
        return app

    def test_setup_and_profile_fit_both_orientations_and_builtin_is_preserved(self):
        for size in ((480,320),(320,480)):
            app=self.app(size);app.cfg.set("autotest_site","Lab")
            with patch.object(AutoTestScreen,"refresh",lambda self:None):
                setup=AutoTestScreen(app)
            app.push(setup);app.render()
            for b in setup.buttons.values():
                self.assertTrue(pygame.Rect((0,app.hdr_h),(app.W,app.H-app.hdr_h)).contains(b.rect))
            original=copy.deepcopy(A.PROFILES[0])
            editor=ProfileScreen(app,A.PROFILES[0]);app.push(editor)
            editor.profile["speed"]="1000";editor.save()
            self.assertEqual(A.PROFILES[0],original)
            self.assertEqual(app.cfg.get("autotest_profiles")[0]["speed"],1000)
            self.assertTrue(app.cfg.get("autotest_profile").startswith("custom-"))

    def test_retained_report_can_be_reviewed_and_saved_without_starting_network_tests(self):
        for size in ((480,320),(320,480)):
            app=self.app(size)
            with patch.object(N,"ThreadJob",side_effect=AssertionError("No probes on review")):
                screen=AutoTestResultsScreen.from_report(app,example())
                app.push(screen);screen.update();app.render()
                screen.toggle_result_view();app.render()
                self.assertTrue(screen.raw_view)
                self.assertEqual(screen.action.label,"Save / copy report")
                self.assertGreaterEqual(screen.result_graph.capacity,4)

    def test_failed_save_retains_report_and_surfaces_error(self):
        report=example();j=job()
        with patch.object(R,"save_to_destination",side_effect=OSError("USB removed")):
            AutoTestResultsScreen.persist(j,report,dict(kind="usb"))
        self.assertIn("Save failed",j.save_message)
        self.assertEqual(report["checks"][0]["status"],"pass")

    def test_library_opens_existing_report(self):
        with tempfile.TemporaryDirectory() as directory,patch.object(R,"LOCAL_ROOT",Path(directory)):
            report=example();R.save_report(directory,report)
            app=self.app((480,320));library=ReportLibraryScreen(app);app.push(library)
            item=next(i for i in library.choices if i["value"]["id"]==report["id"])
            library.select(item)
            self.assertIsInstance(app.stack[-1],AutoTestResultsScreen)
            self.assertEqual(app.stack[-1].job.report["id"],report["id"])


    def test_run_freezes_selected_adapter_and_metadata(self):
        app=self.app((480,320))
        app.cfg.set("autotest_site","Original site")
        app.cfg.set("autotest_interface","eth1")
        adapter=dict(name="eth1",label="USB Ethernet",product="Example",driver="r8152")
        fake=SimpleNamespace(running=True,lines=[],stop=Mock())
        with patch.object(N,"list_ifaces",return_value=[adapter]),patch.object(N,"pick_auto",return_value="eth0"), \
             patch.object(N,"ThreadJob",return_value=fake) as launch:
            setup=AutoTestScreen(app);app.push(setup);setup.start()
        result=app.stack[-1]
        self.assertIsInstance(result,AutoTestResultsScreen)
        app.cfg.set("autotest_interface","eth0");app.cfg.set("autotest_site","Next site")
        self.assertEqual(result.test_iface,"eth1")
        self.assertEqual(result.metadata["site"],"Original site")
        result.act();fake.stop.assert_called_once()
        result.on_exit();self.assertEqual(fake.stop.call_count,2)
        launch.assert_called_once()

    def test_worker_saves_complete_mocked_run_and_embeds_reader(self):
        with tempfile.TemporaryDirectory() as directory,patch.object(R,"LOCAL_ROOT",Path(directory)):
            app=self.app((480,320))
            profile=dict(A.PROFILES[0],checks=["link","address"])
            screen=AutoTestResultsScreen(app,"eth1",dict(label="USB Ethernet"),profile,
                                         dict(site="Lab",outlet="24"),dict(kind="local"))
            j=job()
            with patch.object(A,"clock_synced",return_value=True),patch.object(A,"counters",return_value={}), \
                 patch.object(N,"link_info",return_value=dict(exists=True,carrier=True,speed=1000,duplex="full")), \
                 patch.object(N,"ipv4_cidr",return_value="192.0.2.4/24"), \
                 patch.object(N,"default_gateway",return_value="192.0.2.1"), \
                 patch.object(A,"resolver",return_value="192.0.2.53"):
                screen.worker(j)
            self.assertEqual(j.report["status"],"pass")
            self.assertEqual(json.loads(Path(j.saved_path).read_text()),j.report)
            self.assertIn("Saved JSON",j.save_message)
            self.assertIs(app.autotest_last_report,j.report)
            self.assertEqual(R.load_reports(directory)[0][0]["id"],j.report["id"])

    def test_eject_waits_for_inflight_report_job(self):
        app=self.app((480,320))
        app.autotest_jobs=[SimpleNamespace(running=True)]
        with patch.object(AutoTestScreen,"refresh",lambda self:None):
            setup=AutoTestScreen(app)
        with patch.object(N,"ThreadJob") as launch:
            setup.eject()
        launch.assert_not_called()
        self.assertIn("still running",setup.message)

    def test_next_outlet_preserves_site_profile_and_storage_but_clears_notes(self):
        from netmon.screens.keyboard import KeyboardScreen
        app=self.app((480,320));app.push(Screen(app))
        app.cfg.set("autotest_site","Lab");app.cfg.set("autotest_outlet","24")
        app.cfg.set("autotest_notes","Outlet-specific")
        setup=AutoTestScreen(app);app.push(setup)
        result=AutoTestResultsScreen.from_report(app,example());app.push(result);result.update()
        result.next_outlet()
        self.assertIsInstance(app.stack[-1],KeyboardScreen)
        self.assertEqual(app.cfg.get("autotest_site"),"Lab")
        self.assertEqual(app.cfg.get("autotest_profile"),"quick")
        self.assertEqual(app.cfg.get("autotest_storage"),dict(kind="local"))
        self.assertEqual(app.cfg.get("autotest_outlet"),"")
        self.assertEqual(app.cfg.get("autotest_notes"),"")

    def test_normal_exit_cancels_active_job_and_waits_for_cleanup(self):
        work=SimpleNamespace(running=True)
        work.stop=Mock(side_effect=lambda:setattr(work,"running",False))
        self.assertTrue(finish_autotest_jobs(SimpleNamespace(autotest_jobs=[work])))
        work.stop.assert_called_once()

    def test_exit_grace_is_bounded_for_an_unresponsive_job(self):
        work=SimpleNamespace(running=True,stop=Mock())
        with patch("netmon.screens.autotest.time.monotonic",side_effect=[0,0,31]), \
             patch("netmon.screens.autotest.time.sleep"):
            self.assertFalse(finish_autotest_jobs(SimpleNamespace(autotest_jobs=[work]),30))




if __name__=="__main__":
    unittest.main()
