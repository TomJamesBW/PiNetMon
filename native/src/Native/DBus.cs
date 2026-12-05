using System.Collections;
using System.Net.Sockets;
using System.Text;

namespace PiNetMon.Native;

/// <summary>D-Bus object path (signature 'o').</summary>
public readonly record struct ObjPath(string Value) { public override string ToString() => Value; }

/// <summary>A variant value: its signature plus the value.</summary>
public sealed record Variant(string Sig, object Value)
{
    public static Variant S(string v) => new("s", v);
    public static Variant B(bool v) => new("b", v);
    public static Variant I(int v) => new("i", v);
    public static Variant U(uint v) => new("u", v);
    public static Variant X(long v) => new("x", v);
    public static Variant Bytes(byte[] v) => new("ay", v);
    public static Variant O(string v) => new("o", new ObjPath(v));
}

public sealed class DBusException : Exception
{
    public readonly string Name;
    public DBusException(string name, string message) : base(message) { Name = name; }
    public string Short => Name.Split('.')[^1];
}

public sealed class DBusMessage
{
    public byte Type;
    public uint Serial, ReplySerial;
    public string Path = "", Interface = "", Member = "", ErrorName = "", Sender = "", Signature = "";
    public object?[] Body = Array.Empty<object?>();
}

/// <summary>
/// Minimal native D-Bus client (system bus, EXTERNAL auth). Just enough of the wire protocol
/// for NetworkManager and BlueZ: method calls, replies, errors and signals. Secrets travel
/// over the private socket only, never on a command line.
/// </summary>
public sealed class DBus : IDisposable
{
    readonly Socket sock;
    uint serial;
    readonly List<byte> inbuf = new();
    readonly Queue<DBusMessage> signals = new();
    readonly object gate = new();
    public string UniqueName { get; private set; } = "";

    DBus(Socket s) { sock = s; }

    public static DBus System()
    {
        var addr = Environment.GetEnvironmentVariable("DBUS_SYSTEM_BUS_ADDRESS");
        var path = "/run/dbus/system_bus_socket";
        if (addr != null && addr.StartsWith("unix:path=")) path = addr["unix:path=".Length..].Split(',')[0];
        if (!File.Exists(path) && File.Exists("/var/run/dbus/system_bus_socket")) path = "/var/run/dbus/system_bus_socket";
        var s = new Socket(AddressFamily.Unix, SocketType.Stream, ProtocolType.Unspecified);
        try
        {
            s.Connect(new UnixDomainSocketEndPoint(path));
            var bus = new DBus(s);
            bus.Auth();
            bus.UniqueName = (string)bus.Call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "Hello")[0]!;
            return bus;
        }
        catch { s.Dispose(); throw; }
    }

    void Auth()
    {
        var uid = Libc.getuid().ToString();
        var hex = Convert.ToHexString(Encoding.ASCII.GetBytes(uid)).ToLowerInvariant();
        sock.Send(new byte[] { 0 });
        sock.Send(Encoding.ASCII.GetBytes($"AUTH EXTERNAL {hex}\r\n"));
        var line = ReadLine();
        if (!line.StartsWith("OK")) throw new DBusException("org.freedesktop.DBus.Error.AuthFailed", "D-Bus authentication failed: " + line);
        sock.Send(Encoding.ASCII.GetBytes("BEGIN\r\n"));
    }

    string ReadLine()
    {
        var sb = new StringBuilder();
        var b = new byte[1];
        sock.ReceiveTimeout = 5000;
        while (true)
        {
            if (sock.Receive(b) != 1) throw new IOException("D-Bus closed during auth");
            if (b[0] == '\n') return sb.ToString().TrimEnd('\r');
            sb.Append((char)b[0]);
        }
    }

    public void Dispose() { try { sock.Dispose(); } catch { } }

    // ------------------------------------------------------------------ calls
    public object?[] Call(string dest, string path, string iface, string member, string sig = "", object?[]? args = null, int timeoutMs = 5000)
    {
        lock (gate)
        {
            uint id = ++serial;
            Send(1, 0, id, path, iface, member, dest, sig, args ?? Array.Empty<object?>());
            var until = Environment.TickCount64 + timeoutMs;
            while (true)
            {
                var left = (int)(until - Environment.TickCount64);
                if (left <= 0) throw new DBusException("org.freedesktop.DBus.Error.NoReply", $"{member}: no reply");
                var m = Receive(left);
                if (m == null) continue;
                if ((m.Type == 2 || m.Type == 3) && m.ReplySerial == id)
                {
                    if (m.Type == 3) throw new DBusException(m.ErrorName, m.Body.Length > 0 && m.Body[0] is string s ? s : m.ErrorName);
                    return m.Body;
                }
                if (m.Type == 4) signals.Enqueue(m);
            }
        }
    }

    public object? GetProp(string dest, string path, string iface, string name) =>
        ((Variant)Call(dest, path, "org.freedesktop.DBus.Properties", "Get", "ss", new object?[] { iface, name })[0]!).Value;

    public Dictionary<string, object?> GetAll(string dest, string path, string iface) =>
        Unwrap((IDictionary)Call(dest, path, "org.freedesktop.DBus.Properties", "GetAll", "s", new object?[] { iface })[0]!);

    public void SetProp(string dest, string path, string iface, string name, Variant v) =>
        Call(dest, path, "org.freedesktop.DBus.Properties", "Set", "ssv", new object?[] { iface, name, v });

    public void AddMatch(string rule) => Call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "AddMatch", "s", new object?[] { rule });

    /// <summary>Next queued or incoming signal, or null after the timeout.</summary>
    public DBusMessage? NextSignal(int timeoutMs)
    {
        lock (gate)
        {
            if (signals.Count > 0) return signals.Dequeue();
            var until = Environment.TickCount64 + timeoutMs;
            while (true)
            {
                var left = (int)(until - Environment.TickCount64);
                if (left <= 0) return null;
                var m = Receive(left);
                if (m?.Type == 4) return m;
            }
        }
    }

    /// <summary>a{sv} → plain dictionary of unwrapped values.</summary>
    public static Dictionary<string, object?> Unwrap(IDictionary d)
    {
        var o = new Dictionary<string, object?>();
        foreach (DictionaryEntry e in d) o[e.Key.ToString()!] = e.Value is Variant v ? v.Value : e.Value;
        return o;
    }

    // ------------------------------------------------------------------ wire
    void Send(byte type, byte flags, uint id, string path, string iface, string member, string dest, string sig, object?[] args)
    {
        var body = new Writer();
        var types = SplitSig(sig);
        if (types.Count != args.Length) throw new ArgumentException($"signature {sig} needs {types.Count} args");
        for (int i = 0; i < args.Length; i++) body.Write(types[i], args[i]);
        var fields = new List<object?>();
        void F(byte code, string s, object v) => fields.Add(new object?[] { code, new Variant(s, v) });
        if (path != "") F(1, "o", new ObjPath(path));
        if (iface != "") F(2, "s", iface);
        if (member != "") F(3, "s", member);
        if (dest != "") F(6, "s", dest);
        if (sig != "") F(8, "g", sig);
        var h = new Writer();
        h.Write("y", (byte)'l'); h.Write("y", type); h.Write("y", flags); h.Write("y", (byte)1);
        h.Write("u", (uint)body.Length); h.Write("u", id);
        h.Write("a(yv)", fields);
        h.Align(8);
        var msg = h.ToArray().Concat(body.ToArray()).ToArray();
        int sent = 0;
        while (sent < msg.Length) sent += sock.Send(msg, sent, msg.Length - sent, SocketFlags.None);
    }

    DBusMessage? Receive(int timeoutMs)
    {
        if (!Fill(16, timeoutMs)) return null;
        var head = inbuf.GetRange(0, 16).ToArray();
        bool le = head[0] == 'l';
        uint U32(int o) => le ? BitConverter.ToUInt32(head, o) : (uint)(head[o] << 24 | head[o + 1] << 16 | head[o + 2] << 8 | head[o + 3]);
        uint bodyLen = U32(4), fieldsLen = U32(12);
        int hdrEnd = 16 + (int)fieldsLen;
        int total = ((hdrEnd + 7) & ~7) + (int)bodyLen;
        if (!Fill(total, Math.Max(timeoutMs, 2000))) return null;
        var data = inbuf.GetRange(0, total).ToArray();
        inbuf.RemoveRange(0, total);
        var r = new Reader(data, le);
        var m = new DBusMessage { Type = data[1], Serial = U32(8) };
        r.Pos = 12;
        var fl = (List<object?>)r.Read("a(yv)")!;
        foreach (object?[] f in fl.Cast<object?[]>())
        {
            var v = ((Variant)f[1]!).Value;
            switch ((byte)f[0]!)
            {
                case 1: m.Path = v.ToString()!; break;
                case 2: m.Interface = (string)v; break;
                case 3: m.Member = (string)v; break;
                case 4: m.ErrorName = (string)v; break;
                case 5: m.ReplySerial = (uint)v; break;
                case 7: m.Sender = (string)v; break;
                case 8: m.Signature = (string)v; break;
            }
        }
        r.Align(8);
        var types = SplitSig(m.Signature);
        m.Body = types.Select(t => r.Read(t)).ToArray();
        return m;
    }

    bool Fill(int n, int timeoutMs)
    {
        var buf = new byte[65536];
        var until = Environment.TickCount64 + timeoutMs;
        while (inbuf.Count < n)
        {
            var left = (int)(until - Environment.TickCount64);
            if (left <= 0) return false;
            if (!sock.Poll(Math.Min(left, 500) * 1000, SelectMode.SelectRead)) continue;
            int got = sock.Receive(buf);
            if (got <= 0) throw new IOException("D-Bus connection closed");
            inbuf.AddRange(buf.AsSpan(0, got).ToArray());
        }
        return true;
    }

    // ------------------------------------------------------------------ signatures
    public static List<string> SplitSig(string sig)
    {
        var o = new List<string>();
        int i = 0;
        while (i < sig.Length) { int s = i; SkipType(sig, ref i); o.Add(sig[s..i]); }
        return o;
    }

    static void SkipType(string sig, ref int i)
    {
        char c = sig[i++];
        if (c == 'a') { SkipType(sig, ref i); return; }
        if (c == '(' || c == '{')
        {
            char close = c == '(' ? ')' : '}';
            while (sig[i] != close) SkipType(sig, ref i);
            i++;
        }
    }

    static int AlignOf(char c) => c switch
    {
        'y' or 'g' or 'v' => 1,
        'n' or 'q' => 2,
        'x' or 't' or 'd' or '(' or '{' => 8,
        _ => 4,
    };

    sealed class Writer
    {
        readonly List<byte> b = new();
        public int Length => b.Count;
        public byte[] ToArray() => b.ToArray();
        public void Align(int n) { while (b.Count % n != 0) b.Add(0); }
        void Raw(byte[] x) => b.AddRange(x);

        public void Write(string t, object? v)
        {
            char c = t[0];
            Align(AlignOf(c));
            switch (c)
            {
                case 'y': b.Add(Convert.ToByte(v)); break;
                case 'b': Raw(BitConverter.GetBytes((uint)((bool)v! ? 1 : 0))); break;
                case 'n': Raw(BitConverter.GetBytes(Convert.ToInt16(v))); break;
                case 'q': Raw(BitConverter.GetBytes(Convert.ToUInt16(v))); break;
                case 'i': Raw(BitConverter.GetBytes(Convert.ToInt32(v))); break;
                case 'u': Raw(BitConverter.GetBytes(Convert.ToUInt32(v))); break;
                case 'x': Raw(BitConverter.GetBytes(Convert.ToInt64(v))); break;
                case 't': Raw(BitConverter.GetBytes(Convert.ToUInt64(v))); break;
                case 'd': Raw(BitConverter.GetBytes(Convert.ToDouble(v))); break;
                case 's':
                case 'o':
                    {
                        var s = Encoding.UTF8.GetBytes(v?.ToString() ?? "");
                        Raw(BitConverter.GetBytes((uint)s.Length)); Raw(s); b.Add(0);
                        break;
                    }
                case 'g':
                    {
                        var s = Encoding.ASCII.GetBytes((string)v!);
                        b.Add((byte)s.Length); Raw(s); b.Add(0);
                        break;
                    }
                case 'v':
                    {
                        var vv = (Variant)v!;
                        Write("g", vv.Sig);
                        Write(vv.Sig, vv.Value);
                        break;
                    }
                case 'a':
                    {
                        int lenAt = b.Count;
                        Raw(new byte[4]);
                        var et = t[1..];
                        Align(AlignOf(et[0]));
                        int start = b.Count;
                        if (et == "y" && v is byte[] bytes) Raw(bytes);
                        else if (et[0] == '{')
                        {
                            var kv = SplitSig(et[1..^1]);
                            foreach (DictionaryEntry e in (IDictionary)v!) { Align(8); Write(kv[0], e.Key); Write(kv[1], e.Value); }
                        }
                        else foreach (var e in (IEnumerable)v!) Write(et, e);
                        var len = BitConverter.GetBytes((uint)(b.Count - start));
                        for (int k = 0; k < 4; k++) b[lenAt + k] = len[k];
                        break;
                    }
                case '(':
                    {
                        var parts = SplitSig(t[1..^1]);
                        var vals = (object?[])v!;
                        for (int k = 0; k < parts.Count; k++) Write(parts[k], vals[k]);
                        break;
                    }
                default: throw new NotSupportedException("D-Bus type " + c);
            }
        }
    }

    sealed class Reader
    {
        readonly byte[] d;
        readonly bool le;
        public int Pos;
        public Reader(byte[] data, bool littleEndian) { d = data; le = littleEndian; }
        public void Align(int n) { Pos = (Pos + n - 1) / n * n; }

        byte[] Take(int n)
        {
            var x = d.AsSpan(Pos, n).ToArray();
            Pos += n;
            if (!le) Array.Reverse(x);
            return x;
        }

        public object? Read(string t)
        {
            char c = t[0];
            Align(AlignOf(c));
            switch (c)
            {
                case 'y': return d[Pos++];
                case 'b': return BitConverter.ToUInt32(Take(4)) != 0;
                case 'n': return BitConverter.ToInt16(Take(2));
                case 'q': return BitConverter.ToUInt16(Take(2));
                case 'i': return BitConverter.ToInt32(Take(4));
                case 'u': return BitConverter.ToUInt32(Take(4));
                case 'h': return BitConverter.ToUInt32(Take(4));
                case 'x': return BitConverter.ToInt64(Take(8));
                case 't': return BitConverter.ToUInt64(Take(8));
                case 'd': return BitConverter.ToDouble(Take(8));
                case 's':
                case 'o':
                    {
                        int n = (int)BitConverter.ToUInt32(Take(4));
                        var s = Encoding.UTF8.GetString(d, Pos, n);
                        Pos += n + 1;
                        return c == 'o' ? new ObjPath(s) : s;
                    }
                case 'g':
                    {
                        int n = d[Pos++];
                        var s = Encoding.ASCII.GetString(d, Pos, n);
                        Pos += n + 1;
                        return s;
                    }
                case 'v':
                    {
                        var sig = (string)Read("g")!;
                        return new Variant(sig, Read(sig)!);
                    }
                case 'a':
                    {
                        int n = (int)BitConverter.ToUInt32(Take(4));
                        var et = t[1..];
                        Align(AlignOf(et[0]));
                        int end = Pos + n;
                        if (et == "y") { var x = d.AsSpan(Pos, n).ToArray(); Pos = end; return x; }
                        if (et[0] == '{')
                        {
                            var kv = SplitSig(et[1..^1]);
                            var dict = new Dictionary<object, object?>();
                            while (Pos < end) { Align(8); var k = Read(kv[0])!; dict[k is ObjPath op ? op.Value : k] = Read(kv[1]); }
                            return dict;
                        }
                        var list = new List<object?>();
                        while (Pos < end) list.Add(Read(et));
                        return list;
                    }
                case '(':
                    {
                        var parts = SplitSig(t[1..^1]);
                        return parts.Select(Read).ToArray();
                    }
                default: throw new NotSupportedException("D-Bus type " + c);
            }
        }
    }
}

public static class DictExt
{
    /// <summary>DictionaryEntry view of any IDictionary (Cast&lt;DictionaryEntry&gt; fails on generic dictionaries).</summary>
    public static IEnumerable<DictionaryEntry> Entries(this IDictionary d)
    {
        var e = d.GetEnumerator();
        while (e.MoveNext()) yield return e.Entry;
    }
}
