"""Generate clearly labelled synthetic reports and the offline reader for documentation."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from netmon import reports as R


def make_examples(directory):
    root=Path(directory);root.mkdir(parents=True,exist_ok=True)
    for index,(outlet,status) in enumerate((("Floor 2 / Desk 24","pass"),("Meeting room / AP-03","fail"),
                                          ("Reception / Desk 01","unknown"),("Meeting room / Wi-Fi","pass")),1):
        report=R.new_report("Example Office",outlet,"Field Kit 01",
                            dict(name="eth0",label="Onboard Ethernet",driver="bcmgenet"),"Office network",
                            notes="SIMULATED EXAMPLE — generated for documentation. No physical tests were performed.",
                            technician="Example technician")
        report.update(id=f"{index:032x}",started_at=f"2026-11-29T20:{40+index:02}:00Z",
                      finished_at=f"2026-11-29T20:{40+index:02}:42Z",duration_seconds=42,
                      status=status,clock_synchronised=index!=3,local_timezone="GMT")
        report["checks"]=[
            dict(name="Link",status="pass",value="1000 Mb/s · full",expected="At least 1000 Mb/s",
                 detail="eth0 · onboard Ethernet"),
            dict(name="IPv4 address",status="pass",value="192.0.2.37/24",expected="192.0.2.0/24"),
            dict(name="Switch / port",status="pass",value="EXAMPLE-SW01 / Gi1/0/24",
                 detail="Observed LLDP/CDP information"),
            dict(name="Advertised VLAN",status="fail" if index==2 else "pass",value=20 if index==2 else 10,
                 expected=10,detail="Advertised native/PVID, not an active VLAN test"),
            dict(name="Tagged VLANs observed",status="pass",value="20, 30",tagged_vlans=[20,30],
                 detail="Observed 802.1Q frames; separate from advertised native/PVID information"),
            dict(name="DHCP offers",status="pass",value="192.0.2.5",detail="DISCOVER only; existing lease unchanged"),
            dict(name="Gateway reachability",status="pass",value="2/2 replies · 0.0% loss",
                 metrics=dict(loss_percent=0,average_ms=0.68),evidence="2 packets transmitted, 2 received, 0% packet loss"),
            dict(name="DNS · example.com",status="pass",value="198.51.100.10",detail="2.4 ms · resolver 192.0.2.5"),
            dict(name="HTTPS / TLS",status="unknown" if index==3 else "pass",
                 value="Time unverified" if index==3 else "HTTP 200",
                 detail="Check clock before diagnosing certificates" if index==3 else "Certificate verified; HTTPS response received"),
            dict(name="Interface health",status="pass",value="No counter increase",
                 evidence='{"rx_errors":0,"tx_errors":0,"carrier_changes":0}')]
        if index==4:
            report.update(profile="Wi-Fi connection",adapter=dict(name="wlan0",label="Onboard Wi-Fi",
                          requested_ssid="Example Office Wi-Fi",wifi_target_ready=True,ipv4="192.0.2.38/24"))
            report["checks"]=[
                dict(name="Wi-Fi SSID visibility",status="pass",value="Visible",detail="Example Office Wi-Fi · fresh scan",
                     metrics=dict(signal_percent=75,frequency_mhz=5180)),
                dict(name="Wi-Fi authentication",status="pass",value="Authenticated / associated",
                     detail="Temporary WPA-Personal connection",metrics=dict(authentication_seconds=1.3)),
                dict(name="Wi-Fi time to connect",status="pass",value="4.10 s",
                     metrics=dict(connect_seconds=4.1,bssid="00:11:22:33:44:55",signal_dbm=-52,channel=36)),
                dict(name="Wi-Fi IPv4 configuration",status="pass",value="192.0.2.38/24"),
                dict(name="DNS / HTTPS",status="pass",value="Resolved · HTTP 200"),
                dict(name="Wi-Fi recovery",status="pass",value="Previous connection restored")]
        # Regeneration may replace only our own clearly marked demonstration files.
        import json
        for previous in (root/R.REPORT_DIR).glob("*_"+report["id"]+".json"):
            if not json.loads(previous.read_text()).get("notes","").startswith("SIMULATED EXAMPLE"):
                raise ValueError("Destination contains a non-demo report with a reserved example ID")
            previous.unlink()
        R.save_report(root,report)
    return root/"reportreader.html"


if __name__=="__main__":
    directory=sys.argv[1] if len(sys.argv)>1 else Path(__file__).resolve().parents[1]/"docs/report-examples"
    print(make_examples(directory))
