"""Temporary Wi-Fi association/authentication tests with no credential serialization.

NetworkManager receives secrets over a private D-Bus connection. Its connection is
volatile and bound to that client, never a persistent keyfile or a shell argument.
"""
import time
import uuid
import json

from . import diagnostics as D, wifi as W
from .. import netutil as N

NM = "org.freedesktop.NetworkManager"
PROPS = "org.freedesktop.DBus.Properties"


class NMBackend:
    def __init__(self, iface):
        import dbus
        self.dbus = dbus
        self.bus = dbus.SystemBus(private=True)
        self.iface = iface
        self.connection = self.active = None
        try:
            self.manager = dbus.Interface(self.bus.get_object(NM,"/org/freedesktop/NetworkManager"),NM)
            self.device = self.manager.GetDeviceByIpIface(iface,timeout=5)
            self.device_props = self.properties(self.device)
            device = self.device_props.GetAll(NM+".Device",timeout=5)
            if int(device["DeviceType"]) != 2 or not device["Managed"]:
                raise RuntimeError("Wi-Fi adapter must be managed by NetworkManager")
            self.previous_active = str(device.get("ActiveConnection","/"))
            self.previous_connection = None
            if self.previous_active != "/":
                active = self.properties(self.previous_active).GetAll(NM+".Connection.Active",timeout=5)
                self.previous_connection = str(active["Connection"])
            self.wireless = dbus.Interface(self.bus.get_object(NM,self.device),NM+".Device.Wireless")
        except BaseException:
            self.bus.close()
            raise

    def properties(self,path):
        return self.dbus.Interface(self.bus.get_object(NM,path),PROPS)

    def scan(self,job):
        previous = int(self.device_props.Get(NM+".Device.Wireless","LastScan",timeout=5))
        requested = False
        try:
            self.wireless.RequestScan(self.dbus.Dictionary({},signature="sv"),timeout=5)
            requested = True
        except Exception:
            pass  # A busy scan may still provide useful cached visibility.
        until = time.monotonic()+8
        fresh = False
        while requested and time.monotonic()<until:
            if job.cancel:
                raise D.Cancelled()
            current = int(self.device_props.Get(NM+".Device.Wireless","LastScan",timeout=5))
            if current > previous:
                fresh = True
                break
            time.sleep(.2)
        aps=[]
        for path in self.wireless.GetAccessPoints(timeout=5):
            data=self.properties(path).GetAll(NM+".AccessPoint",timeout=5)
            aps.append(dict(path=str(path),ssid=bytes(data["Ssid"]).decode("utf-8","replace"),
                            bssid=str(data.get("HwAddress","")),signal_percent=int(data.get("Strength",0)),
                            frequency_mhz=int(data.get("Frequency",0))))
        return aps,fresh

    def activate(self,ssid,password,security,hidden,ap_path="/"):
        dbus=self.dbus
        settings={
            "connection":{"id":"PiNetMon AutoTest "+uuid.uuid4().hex[:8],"uuid":str(uuid.uuid4()),
                          "type":"802-11-wireless","interface-name":self.iface,"autoconnect":dbus.Boolean(False)},
            "802-11-wireless":{"ssid":dbus.ByteArray(ssid.encode("utf-8")),"mode":"infrastructure",
                               "hidden":dbus.Boolean(hidden)},
            "ipv4":{"method":"auto","may-fail":dbus.Boolean(False),"dhcp-timeout":dbus.Int32(30),
                    "route-metric":dbus.Int64(6000),"dns-priority":dbus.Int32(6000)},
            "ipv6":{"method":"disabled"}}
        if security != "open":
            settings["802-11-wireless-security"]={"key-mgmt":security,"psk":password,
                                                  "psk-flags":dbus.UInt32(0)}
        typed=dbus.Dictionary({key:dbus.Dictionary(value,signature="sv") for key,value in settings.items()},
                              signature="sa{sv}")
        try:
            self.connection,self.active,_=self.manager.AddAndActivateConnection2(
                typed,self.device,dbus.ObjectPath(ap_path),
                dbus.Dictionary({"persist":"volatile","bind-activation":"dbus-client"},signature="sv"),timeout=8)
            self.connection,self.active=str(self.connection),str(self.active)
        finally:
            # Do not keep a second credential copy on the backend object.
            if "802-11-wireless-security" in settings:
                settings["802-11-wireless-security"].pop("psk",None)
            typed.clear()

    def status(self):
        device=self.device_props.GetAll(NM+".Device",timeout=5)
        return dict(state=int(device["State"]),reason=int(device.get("StateReason",(0,0))[1]),
                    active=str(device.get("ActiveConnection","/")))

    def on_target(self):
        status=self.status()
        return status["active"]==self.active and status["state"]==100

    def cleanup(self):
        """Preserve a manual external connection change; otherwise restore the old one."""
        restored=False
        message="Temporary Wi-Fi connection removed."
        try:
            current=self.status()["active"]
            current_connection=None
            if current!="/":
                current_connection=str(self.properties(current).Get(NM+".Connection.Active","Connection",timeout=5))
            external=current not in ("/",self.active,self.previous_active)
            if self.active and current==self.active:
                self.manager.DeactivateConnection(self.dbus.ObjectPath(self.active),timeout=5)
            if self.previous_connection and current_connection==self.previous_connection:
                restored=True
                message="Previous Wi-Fi connection is active."
            elif external:
                message="Connection changed externally; that connection was left in place."
            elif self.previous_connection:
                if current==self.previous_active:
                    restored=True
                else:
                    active=self.manager.ActivateConnection(self.dbus.ObjectPath(self.previous_connection),
                                                           self.device,self.dbus.ObjectPath("/"),timeout=5)
                    until=time.monotonic()+15
                    while time.monotonic()<until:
                        status=self.status()
                        if status["active"]==str(active) and status["state"]==100:
                            restored=True
                            break
                        time.sleep(.2)
                message="Previous Wi-Fi connection restored." if restored else "Previous Wi-Fi connection did not finish restoring; check Interfaces."
            else:
                restored=True
                message="Temporary connection removed; no previous active Wi-Fi connection."
            return restored,message
        finally:
            # A volatile connection is removed on disconnect; explicitly remove it
            # too when activation failed before a usable active connection existed.
            if self.connection:
                try:
                    self.dbus.Interface(self.bus.get_object(NM,self.connection),NM+".Settings.Connection").Delete(timeout=5)
                except Exception:
                    pass
            self.bus.close()


class WifiSession:
    def __init__(self,job,iface,profile,password,record):
        self.job,self.iface,self.profile,self.password,self.record=job,iface,profile,password,record
        self.backend=None

    def result(self,name,status,value,detail="",metrics=None,evidence=""):
        self.record(self.job,name,status,value,detail,evidence=evidence)
        if metrics is not None:
            self.job.report["checks"][-1]["metrics"]=metrics

    def connect(self):
        try:
            return self._connect()
        except D.Cancelled:
            raise
        except Exception:
            # D-Bus errors can include settings: never stringify them into logs.
            self.result("Wi-Fi connection","unknown","Connection test unavailable",
                        "Check the Wi-Fi radio, regulatory country and NetworkManager-managed adapter. D-Bus support is required; error details are withheld to protect credentials.")
            return False
        finally:
            self.password=None

    def _connect(self):
        if self.job.cancel:
            raise D.Cancelled()
        self.backend=NMBackend(self.iface)
        aps,fresh=self.backend.scan(self.job)
        if self.job.cancel:
            raise D.Cancelled()
        candidates=[ap for ap in aps if ap["ssid"]==self.profile["wifi_ssid"]]
        ap=max(candidates,key=lambda a:a["signal_percent"]) if candidates else {}
        self.result("Wi-Fi SSID visibility","pass" if candidates and fresh else "unknown",
                    "Visible" if candidates and fresh else "Listed in cached scan" if candidates else "Not observed",
                    self.profile["wifi_ssid"]+" · "+("fresh scan" if fresh else "scan freshness unverified"),
                    dict(signal_percent=ap.get("signal_percent"),frequency_mhz=ap.get("frequency_mhz")))
        start=time.monotonic()
        self.backend.activate(self.profile["wifi_ssid"],self.password,self.profile["wifi_security"],
                              self.profile["wifi_hidden"],ap.get("path","/"))
        authentication=None
        states=[]
        while time.monotonic()-start<45:
            if self.job.cancel:
                raise D.Cancelled()
            state=self.backend.status()
            current=state["active"]==self.backend.active
            if not states or states[-1]["state"]!=state["state"] or states[-1]["reason"]!=state["reason"]:
                states.append(dict(state=state["state"],reason=state["reason"],test_connection=current,
                                   elapsed_seconds=round(time.monotonic()-start,3)))
            if current and 70<=state["state"]<=100 and authentication is None:
                authentication=time.monotonic()-start
                self.result("Wi-Fi authentication","pass",
                            "Open association (no password authentication)" if self.profile["wifi_security"]=="open" else "Authenticated / associated",
                            "NetworkManager reached IP configuration on the requested temporary connection.",
                            dict(authentication_seconds=round(authentication,3)))
            if current and state["state"]==100:
                duration=time.monotonic()-start
                details=W.link(self.iface)
                self.result("Wi-Fi time to connect","pass",f"{duration:.2f} s",
                            "Activation includes association/authentication and IPv4 configuration.",
                            dict(connect_seconds=round(duration,3),bssid=details.get("bssid"),
                                 signal_dbm=details.get("signal"),channel=details.get("channel"),
                                 ipv4=N.ipv4_cidr(self.iface)),evidence=json.dumps(states))
                self.job.report["checks"][-1]["states"]=states
                self.result("Wi-Fi IPv4 configuration","pass",N.ipv4_cidr(self.iface) or "Address configured",
                            "NetworkManager completed IPv4 activation on the test connection.")
                return True
            if state["state"]==120 and state["active"] in (self.backend.active,"/"):
                break
            time.sleep(.15)
        if authentication is None:
            self.result("Wi-Fi authentication","fail","Association/authentication did not complete",
                        "A password problem, unsupported security, RF loss or AP policy may be responsible; this is not proof of a wrong password. "
                        "Last NetworkManager state/reason: "+(str(states[-1]["state"])+"/"+str(states[-1]["reason"]) if states else "not observed"))
            self.result("Wi-Fi IPv4 configuration","skipped","No authenticated association")
        else:
            failed=bool(states and states[-1]["state"]==120 and states[-1]["reason"] in (5,15,16,17))
            self.result("Wi-Fi IPv4 configuration","fail" if failed else "unknown","IPv4 configuration did not complete",
                        "Authentication completed; NetworkManager addressing reason "+str(states[-1]["reason"]) if states else "")
        self.result("Wi-Fi time to connect","unknown","Connection did not become IPv4-ready within the test window",
                    "Authentication may succeed while addressing fails.",
                    dict(elapsed_seconds=round(time.monotonic()-start,3)),evidence=json.dumps(states))
        self.job.report["checks"][-1]["states"]=states
        return False

    def on_target(self):
        try:
            return self.backend is not None and self.backend.on_target()
        except Exception:
            return None

    def cleanup(self):
        self.password=None
        if self.backend is None:
            return
        try:
            ok,message=self.backend.cleanup()
            self.result("Wi-Fi recovery","pass" if ok else "warning",message)
        except Exception:
            self.result("Wi-Fi recovery","warning","Could not confirm previous connection restoration",
                        "Temporary client connection closed; check Interfaces. Credential-bearing errors are not recorded.")
            try:
                self.backend.bus.close()
            except Exception:
                pass
