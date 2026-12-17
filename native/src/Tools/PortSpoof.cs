using System.Net;
using System.Net.Sockets;
using System.Text;

namespace PiNetMon.Tools;

/// <summary>
/// Tests → Port Spoof: open TCP ports on this unit so a scanner elsewhere sees them, to test
/// VLAN ACLs, switch and firewall rules. Open = listen on every address (IPv4 and IPv6) and
/// answer each connection with a one-line banner naming this unit, then close. Shut = no
/// listener, so the kernel resets and a scanner reports "closed"; "filtered" on the far side
/// means something in the path dropped it. Listeners live in the app (they stay open after
/// leaving the screen and end when shut, when the app restarts or at shutdown). TCP only.
/// Same behaviour as python/netmon/tools/portspoof.py.
/// </summary>
public static class PortSpoof
{
    public static readonly (int Port, string Name)[] Common =
    {
        (21, "FTP"), (22, "SSH"), (23, "Telnet"), (25, "SMTP"), (53, "DNS"), (80, "HTTP"),
        (110, "POP3"), (135, "MS RPC"), (139, "NetBIOS"), (143, "IMAP"), (389, "LDAP"),
        (443, "HTTPS"), (445, "SMB"), (1433, "MS SQL"), (3306, "MySQL"), (3389, "RDP"),
        (5060, "SIP"), (5900, "VNC"), (8080, "HTTP alt"), (8443, "HTTPS alt"), (9100, "Printer"),
    };
    public const int MaxOpen = 256, MaxCustom = 64;

    public sealed class Listener
    {
        public required Socket Sock;
        public int Hits;
        public string? Last;
        public DateTime LastAt;
    }

    static readonly object gate = new();
    static readonly Dictionary<int, Listener> ports = new();
    static readonly Dictionary<int, string> Errors = new();
    public static string Label = "PiNetMon";
    public static int Hits;
    public static (string Ip, int Port, DateTime At)? Last;
    public static volatile int Version;

    public static string Name(int port) =>
        Common.FirstOrDefault(c => c.Port == port).Name ?? TcpPortScan.Service(port);

    public static List<int> ParseCustom(string spec)
    {
        List<int> p;
        try { p = TcpPortScan.ParsePorts(spec); }
        catch (FormatException) { throw new FormatException("use numbers 1–65535, e.g. 8000 or 9000-9005"); }
        if (p.Count > MaxCustom) throw new FormatException($"at most {MaxCustom} ports at a time");
        return p;
    }

    public static string CustomToText(IEnumerable<int> p) => string.Join(",", p.Distinct().OrderBy(x => x));

    /// <summary>TCP ports something on this unit is listening on (/proc/net/tcp and tcp6).</summary>
    public static HashSet<int> SystemListeners(string proc = "/proc/net")
    {
        var found = new HashSet<int>();
        foreach (var f in new[] { "tcp", "tcp6" })
        {
            try
            {
                foreach (var line in File.ReadLines(Path.Combine(proc, f)).Skip(1))
                {
                    var parts = line.Split(' ', StringSplitOptions.RemoveEmptyEntries);
                    if (parts.Length > 3 && parts[3] == "0A")
                        found.Add(Convert.ToInt32(parts[1][(parts[1].LastIndexOf(':') + 1)..], 16));
                }
            }
            catch { }
        }
        return found;
    }

    public static bool IsOpen(int port) { lock (gate) return ports.ContainsKey(port); }
    public static List<int> OpenPorts() { lock (gate) return ports.Keys.OrderBy(p => p).ToList(); }
    public static Listener? Info(int port) { lock (gate) return ports.GetValueOrDefault(port); }
    public static string? Error(int port) { lock (gate) return Errors.GetValueOrDefault(port); }

    /// <summary>Start listening on port; returns null or an error message.</summary>
    public static string? Open(int port)
    {
        lock (gate)
        {
            if (ports.ContainsKey(port)) return null;
            if (ports.Count >= MaxOpen) return Fail(port, $"{MaxOpen} ports already open");
            Socket sock;
            try { sock = Listen(port); }
            catch (SocketException e) when (e.SocketErrorCode == SocketError.AddressAlreadyInUse) { return Fail(port, "in use by another service"); }
            catch (SocketException e) when (e.SocketErrorCode == SocketError.AccessDenied) { return Fail(port, "needs root (ports below 1024)"); }
            catch (SocketException e) { return Fail(port, e.Message); }
            var l = new Listener { Sock = sock };
            ports[port] = l;
            Errors.Remove(port);
            Version++;
            new Thread(() => Serve(port, l)) { IsBackground = true, Name = $"portspoof-{port}" }.Start();
            return null;
        }
    }

    public static void Shut(int port)
    {
        lock (gate)
        {
            Errors.Remove(port);
            if (ports.Remove(port, out var l)) l.Sock.Dispose();
            Version++;
        }
    }

    public static void ShutAll() { foreach (var p in OpenPorts()) Shut(p); }

    public static string? Toggle(int port)
    {
        if (IsOpen(port)) { Shut(port); return null; }
        return Open(port);
    }

    static string Fail(int port, string msg) { Errors[port] = msg; Version++; return msg; }

    static Socket Listen(int port)
    {
        Socket s;
        try
        {
            s = new Socket(AddressFamily.InterNetworkV6, SocketType.Stream, ProtocolType.Tcp) { DualMode = true };
            try { s.SetSocketOption(SocketOptionLevel.Socket, SocketOptionName.ReuseAddress, true); s.Bind(new IPEndPoint(IPAddress.IPv6Any, port)); }
            catch { s.Dispose(); throw; }
        }
        catch (SocketException e) when (e.SocketErrorCode is not (SocketError.AddressAlreadyInUse or SocketError.AccessDenied))
        {
            s = new Socket(AddressFamily.InterNetwork, SocketType.Stream, ProtocolType.Tcp);   // no IPv6 on this unit
            try { s.SetSocketOption(SocketOptionLevel.Socket, SocketOptionName.ReuseAddress, true); s.Bind(new IPEndPoint(IPAddress.Any, port)); }
            catch { s.Dispose(); throw; }
        }
        s.Listen(32);
        return s;
    }

    static void Serve(int port, Listener l)
    {
        while (true)
        {
            Socket conn;
            try { conn = l.Sock.Accept(); }
            catch (ObjectDisposedException) { return; }       // shut
            catch (SocketException) { lock (gate) if (ports.GetValueOrDefault(port) != l) return; continue; }
            string ip = "?";
            try
            {
                if (conn.RemoteEndPoint is IPEndPoint ep) ip = (ep.Address.IsIPv4MappedToIPv6 ? ep.Address.MapToIPv4() : ep.Address).ToString();
                conn.Blocking = false;
                conn.Send(Encoding.ASCII.GetBytes($"{Label} port spoof tcp/{port}\r\n"));
            }
            catch { }
            finally { conn.Dispose(); }
            var now = DateTime.UtcNow;
            lock (gate)
            {
                l.Hits++; l.Last = ip; l.LastAt = now;
                Hits++;
                Last = (ip, port, now);
                Version++;
            }
        }
    }
}
