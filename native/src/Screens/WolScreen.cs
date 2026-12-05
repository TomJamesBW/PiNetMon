using System.Net;
using System.Net.Sockets;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.Native;
using PiNetMon.Tools;
using PiNetMon.UI;

namespace PiNetMon.Tools
{
    /// <summary>Wake-on-LAN magic packets (wol.py).</summary>
    public static class Wol
    {
        /// <summary>Accepts aa:bb:cc:dd:ee:ff, aa-bb-..., aabb.ccdd.eeff or aabbccddeeff.</summary>
        public static string NormalizeMac(string s)
        {
            var h = Regex.Replace(s ?? "", "[^0-9a-fA-F]", "");
            if (h.Length != 12 || Regex.IsMatch((s ?? "").Trim(), @"[^0-9a-fA-F:\-. ]")) throw new FormatException($"'{s}' is not a MAC address");
            if ((Convert.ToInt32(h[..2], 16) & 1) != 0) throw new FormatException("that's a multicast MAC, not a device");
            return string.Join(":", Enumerable.Range(0, 6).Select(i => h.Substring(i * 2, 2))).ToLowerInvariant();
        }

        public static byte[] MagicPacket(string mac)
        {
            var m = Convert.FromHexString(mac.Replace(":", ""));
            return Enumerable.Repeat((byte)0xff, 6).Concat(Enumerable.Range(0, 16).SelectMany(_ => m)).ToArray();
        }

        public static string? SubnetBroadcast(string iface)
        {
            var a = Diagnostics.ParseCidr(N.Ipv4Cidr(iface));
            return a == null ? null : Diagnostics.FromU(a.Broadcast).ToString();
        }

        public static List<string> Send(string mac, string iface, string dest = "subnet", int port = 9, int repeat = 3)
        {
            mac = NormalizeMac(mac);
            var payload = MagicPacket(mac);
            var sent = new List<string>();
            var targets = new List<string>();
            if (dest == "subnet") { var b = SubnetBroadcast(iface); if (b != null) targets.Add(b); targets.Add("255.255.255.255"); }
            else if (dest == "global") targets.Add("255.255.255.255");
            else targets.Add(dest);
            using (var s = new Socket(AddressFamily.InterNetwork, SocketType.Dgram, ProtocolType.Udp))
            {
                s.EnableBroadcast = true;
                try { s.SetRawSocketOption(1, 25, System.Text.Encoding.ASCII.GetBytes(iface)); } catch { }
                foreach (var t in targets.Distinct())
                {
                    bool ok = true;
                    for (int i = 0; i < repeat; i++)
                    {
                        try { s.SendTo(payload, new IPEndPoint(IPAddress.Parse(t), port)); }
                        catch (SocketException e) { sent.Add($"✗ UDP to {t}:{port}: {e.Message}"); ok = false; break; }
                    }
                    if (ok) sent.Add($"UDP {t}:{port} ×{repeat}");
                }
            }
            // Raw Ethernet WoL frame (EtherType 0x0842): reaches NICs that only watch L2.
            var li = N.Link(iface);
            if (li.Mac != "")
            {
                try
                {
                    using var r = new RawPacket(iface, 0x0842, promiscuous: false);
                    var frame = Enumerable.Repeat((byte)0xff, 6).Concat(Convert.FromHexString(li.Mac.Replace(":", ""))).Concat(new byte[] { 0x08, 0x42 }).Concat(payload).ToArray();
                    for (int i = 0; i < repeat; i++) r.Send(frame);
                    sent.Add($"Ethernet 0x0842 broadcast ×{repeat}");
                }
                catch (Exception) { }
            }
            return sent;
        }

        /// <summary>Ping until the host answers. Returns seconds taken or null.</summary>
        public static double? WaitAwake(N.ThreadJob job, string ip, string iface, int timeout = 180)
        {
            var t0 = DateTime.UtcNow;
            job.Emit($"Waiting for {ip} to answer ping (up to {timeout / 60} min)…", T.DIM);
            while ((DateTime.UtcNow - t0).TotalSeconds < timeout)
            {
                if (job.Cancel) return null;
                var (rc, _) = N.Sh(new[] { "ping", "-n", "-c", "1", "-W", "1", ip }, 3);
                if (rc == 0)
                {
                    double took = (DateTime.UtcNow - t0).TotalSeconds;
                    job.Emit($"✓ {ip} is awake (answered after {took:0}s)", T.GOOD);
                    return took;
                }
                Thread.Sleep(1000);
            }
            job.Emit($"✗ {ip} did not answer within {timeout / 60} min. Check WoL is enabled in BIOS/NIC and the PC has standby power. Some only wake from sleep, not from full power-off.", T.BAD);
            return null;
        }
    }
}

namespace PiNetMon.Screens
{
    public sealed record WolTarget(string Mac, string Ip, string Name);

    public sealed class WolScreen : Screen
    {
        static readonly string[] Dests = { "subnet", "global", "custom" };
        string mac, ip, name;
        List<string> ifaces = new();
        string ifc = "", custom = "";
        int destI, port = 9, idx;
        N.ThreadJob? job;
        Button bMac = null!, bGo = null!, bIface = null!, bDest = null!, bPort = null!, bIp = null!;
        ListView<WolTarget> list = null!;
        LogView log = null!;

        public WolScreen(App app, string mac = "", string ip = "", string name = "") : base(app) { Title = "Wake-on-LAN"; this.mac = mac; this.ip = ip; this.name = name; }

        protected override void Build()
        {
            int y = Hdr + M;
            ifaces = N.ListIfaces().Where(d => d.Kind is "ethernet" or "wifi").Select(d => d.Name).ToList();
            ifc = ifaces.Contains(App.Iface) ? App.Iface : ifaces.FirstOrDefault() ?? App.Iface;
            int bw = 96;
            bMac = Add(new Button(new R(M, y, W - 3 * M - bw, 36), "", EditMac, "field", fontSize: 15, align: "left"));
            bGo = Add(new Button(new R(W - M - bw, y, bw, 36), "⚡ Wake", Wake, "primary", fontSize: 16) { Icon = "bolt" });
            bGo.Label = "Wake";
            y += 36 + M;
            int cw = (W - 4 * M) / 3;
            bIface = Add(new Button(new R(M, y, cw, 30), "", CycleIface, "chip", fontSize: 13));
            bDest = Add(new Button(new R(2 * M + cw, y, cw, 30), "", CycleDest, "chip", fontSize: 13));
            bPort = Add(new Button(new R(3 * M + 2 * cw, y, W - 4 * M - 2 * cw, 30), "", CyclePort, "chip", fontSize: 13));
            y += 30 + M;
            bIp = Add(new Button(new R(M, y, W - 2 * M, 30), "", EditIp, "field", fontSize: 13, align: "left"));
            y += 30 + M;
            int rest = H - y - M;
            int lh = rest * (Portrait ? 50 : 55) / 100;
            list = Add(new ListView<WolTarget>(new R(M, y, W - 2 * M, lh - M), 32, RenderRow, Pick, "Woken machines are remembered here"));
            y += lh;
            log = Add(new LogView(new R(M, y, W - 2 * M, H - y - M), 12, 2));
            Refresh();
        }

        List<WolTarget> Saved() => Cfg.Arr("wol_targets").Select(n => new WolTarget(N.S(n, "mac"), N.S(n, "ip"), N.S(n, "name"))).Where(t => t.Mac != "").ToList();

        void Refresh()
        {
            bMac.Label = mac != "" ? $"MAC: {mac}" : "MAC: tap to enter (aa:bb:cc:dd:ee:ff)";
            bIface.Label = $"{ifc} ▸";
            var bc = Wol.SubnetBroadcast(ifc) ?? "no IP";
            bDest.Label = Dests[destI] switch { "subnet" => $"To {bc}", "global" => "To 255.255.255.255", _ => $"To {(custom != "" ? custom : "…")}" };
            bPort.Label = $"UDP port {port}";
            bIp.Label = ip != "" ? $"Then ping: {ip} (shows when it's awake)" : "Then ping: tap to add IP (optional)";
            list.SetItems(Saved());
        }

        void EditMac() => Keyboard("MAC address", mac, v =>
        {
            try { mac = Wol.NormalizeMac(v); }
            catch (FormatException e) { log.Append($"✗ {e.Message}", T.BAD); return; }
            Refresh();
        });

        void EditIp() => Keyboard("IP to ping after waking (optional)", ip, v =>
        {
            v = v.Trim();
            if (v != "" && !N.IsIp(v)) { log.Append($"✗ '{v}' is not an IP address", T.BAD); return; }
            ip = v;
            Refresh();
        }, allowEmpty: true);

        void CycleIface()
        {
            if (ifaces.Count == 0) return;
            ifc = ifaces.Contains(ifc) ? ifaces[(ifaces.IndexOf(ifc) + 1) % ifaces.Count] : ifaces[0];
            Refresh();
        }

        void CycleDest()
        {
            destI = (destI + 1) % Dests.Length;
            if (Dests[destI] == "custom")
                Keyboard("Send to IP (e.g. remote subnet broadcast)", custom, v =>
                {
                    if (N.IsIp(v)) custom = v.Trim();
                    else { log.Append("✗ enter an IP, e.g. 10.20.30.255 (directed broadcast for another subnet)", T.BAD); destI = 0; }
                    Refresh();
                });
            Refresh();
        }

        void CyclePort() { port = port == 9 ? 7 : 9; Refresh(); }

        void Pick(WolTarget t)
        {
            mac = t.Mac; ip = t.Ip; name = t.Name;
            log.Append($"Loaded {(t.Name != "" ? t.Name : t.Mac)}", T.DIM);
            Refresh();
        }

        void RenderRow(R r, WolTarget t, bool pressed)
        {
            Ui.C.Card(r, 7, pressed ? T.PANEL2 : T.PANEL);
            Ui.TextF(T.Font(13, true), t.Name != "" ? t.Name : t.Mac, T.FG, r.X + 8, r.CenterY, Anchor.MidLeft, r.W * 0.5);
            Ui.TextF(T.Font(11), t.Mac + (t.Ip != "" ? $" · {t.Ip}" : ""), T.DIM, r.Right - 8, r.CenterY, Anchor.MidRight, r.W * 0.48);
        }

        void Wake()
        {
            if (job is { Running: true }) { job.Stop(); return; }
            if (mac == "") { EditMac(); return; }
            var dest = Dests[destI] == "custom" ? custom : Dests[destI];
            var (m, i, f, p, n) = (mac, ip, ifc, port, name);
            Remember(m, i, n);
            job = new N.ThreadJob(j =>
            {
                j.Emit($"Waking {(n != "" ? n : m)} via {f}", T.HEAD);
                foreach (var line in Wol.Send(m, f, dest, p))
                    j.Emit(line.StartsWith("✗") ? line : "  " + line, line.StartsWith("✗") ? T.BAD : T.GOOD);
                if (i != "") Wol.WaitAwake(j, i, f);
                else j.Emit("Magic packet sent. Add an IP to confirm the machine wakes.", T.DIM);
            });
            idx = 0;
        }

        void Remember(string m, string i, string n)
        {
            var lst = Saved().Where(t => t.Mac != m).ToList();
            lst.Insert(0, new WolTarget(m, i, n));
            lst = lst.Take(12).ToList();
            Cfg.Set("wol_targets", new JsonArray(lst.Select(t => (JsonNode?)new JsonObject { ["mac"] = t.Mac, ["ip"] = t.Ip, ["name"] = t.Name }).ToArray()));
            list.SetItems(lst);
        }

        public override void OnExit() => job?.Stop();

        public override bool Update()
        {
            bool changed = false, running = job is { Running: true };
            var lbl = running ? "Stop" : "Wake";
            if (lbl != bGo.Label) { bGo.Label = lbl; bGo.Style = running ? "stop" : "primary"; bGo.Icon = running ? "stop" : "bolt"; changed = true; }
            if (job != null)
            {
                var fresh = job.Lines.From(idx);
                if (fresh.Count > 0) { idx += fresh.Count; log.Extend(fresh.Select(l => (l.Text, l.Colour))); changed = true; }
            }
            return changed;
        }
    }
}
