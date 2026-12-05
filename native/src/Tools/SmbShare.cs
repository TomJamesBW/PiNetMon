using System.Diagnostics;
using System.Net.Sockets;
using System.Text.Json;
using System.Text.RegularExpressions;
using Capture = PiNetMon.Tools.Capture;
using PiNetMon.Core;
using PiNetMon.Gfx;

namespace PiNetMon.Tools;

/// <summary>
/// Device → Host SMB: share the Share folder of a prepared PiNetMon USB drive over SMB (smbshare.py).
/// smbd runs as a transient systemd unit with runtime-only config and password database under
/// /run/netmon/smb; the share ends at reboot or when turned off.
/// </summary>
public static class SmbShare
{
    public const string Unit = "pinetmon-smb";
    public const string RunDir = "/run/netmon/smb";
    public const string Mount = "/media/netmon-share";
    public const string ShareDir = "Share", ShareName = "Share", ServiceUser = "pinetmon-smb";
    public static readonly Dictionary<string, string> Protocols = new() { ["SMB2_02"] = "SMB 2.0 or newer", ["SMB3_00"] = "SMB 3.0 or newer" };
    static readonly Regex UserRe = new("^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$");
    static readonly HashSet<string> Reserved = new() { "root", "nobody", "guest", "admin", "administrator", ServiceUser };

    public sealed class Job : N.ThreadJob
    {
        public volatile bool Ok;
        public Job(Action<Job> fn) : base(_ => { }, false) { Start(_ => fn(this)); }
    }

    public static string? Smbd() => new[] { "/usr/sbin/smbd", "/usr/local/sbin/smbd" }.FirstOrDefault(File.Exists) ?? N.Which("smbd");
    public static bool Prepared(UsbPart p) => p.Label.ToLowerInvariant() == "pinetmonusb" && p.FsType is "exfat" or "vfat";
    public static List<UsbPart> PreparedDrives(List<UsbPart>? parts = null) => (parts ?? Capture.UsbPartitions()).Where(Prepared).ToList();

    public static string ValidateUser(string? name)
    {
        name = (name ?? "").Trim();
        if (!UserRe.IsMatch(name)) throw new FormatException("Username: 1–32 letters, digits, dot, dash or underscore");
        if (Reserved.Contains(name.ToLowerInvariant())) throw new FormatException($"'{name}' is reserved; choose another username");
        return name;
    }

    public static string ValidatePassword(string? password)
    {
        if (password == null || password.Length < 8 || password.Length > 64) throw new FormatException("Password: 8–64 characters");
        if (password.IndexOfAny(new[] { '\r', '\n', '\0' }) >= 0) throw new FormatException("Password cannot contain line breaks");
        return password;
    }

    public static string NetbiosName(string device)
    {
        var name = Regex.Replace((device ?? "").Replace(' ', '-'), "[^A-Za-z0-9-]", "");
        name = name[..Math.Min(15, name.Length)].Trim('-');
        return (name == "" ? "PiNetMon" : name).ToUpperInvariant();
    }

    public static string SmbConf(string minProtocol, string path, string runDir = RunDir, string name = "PINETMON")
    {
        if (!Protocols.ContainsKey(minProtocol)) throw new FormatException("Choose SMB 2.0 or SMB 3.0 minimum");
        string R(string s) => Path.Combine(runDir, s);
        var lines = new List<string>
        {
            "# Written by PiNetMon Host SMB. Runtime only: removed at reboot or when sharing stops.", "[global]", "server role = standalone server",
            "workgroup = WORKGROUP", $"netbios name = {name}", "server string = PiNetMon", "disable netbios = yes", "smb ports = 445",
            $"server min protocol = {minProtocol}", "server max protocol = SMB3", "security = user", "map to guest = never", "restrict anonymous = 2",
            $"passdb backend = tdbsam:{R("private/passdb.tdb")}", $"private dir = {R("private")}", $"lock directory = {R("lock")}", $"state directory = {R("state")}",
            $"cache directory = {R("cache")}", $"pid directory = {runDir}", $"ncalrpc dir = {R("ncalrpc")}", $"username map = {R("users.map")}",
            $"log file = {R("smbd.log")}", "max log size = 256", "logging = file", "load printers = no", "printing = bsd", "printcap name = /dev/null",
            "disable spoolss = yes", "multicast dns register = no", "unix extensions = no", "wide links = no",
        };
        if (minProtocol == "SMB3_00") lines.Add("server smb encrypt = desired");
        lines.AddRange(new[]
        {
            "", $"[{ShareName}]", $"path = {path}", "comment = PiNetMon USB Share folder", "read only = no", "browseable = yes",
            $"valid users = {ServiceUser}", $"force user = {ServiceUser}", "follow symlinks = no", "create mask = 0664", "directory mask = 0775", "",
        });
        return string.Join("\n", lines);
    }

    static string StatePath => Path.Combine(RunDir, "state.json");

    static bool UnitActive() => N.Have("systemctl") && N.Sh(new[] { "systemctl", "is-active", Unit }, 5).Out.Trim() is "active" or "activating";
    static bool PidAlive(int pid) { try { Process.GetProcessById(pid); return true; } catch { return false; } }

    /// <summary>The running share's details (empty when off).</summary>
    public static Dictionary<string, string> Status()
    {
        try
        {
            var state = JsonSerializer.Deserialize<Dictionary<string, JsonElement>>(File.ReadAllText(StatePath));
            if (state == null) return new();
            bool alive = state.TryGetValue("pid", out var pid) && pid.ValueKind == JsonValueKind.Number ? PidAlive(pid.GetInt32()) : UnitActive();
            return alive ? state.ToDictionary(k => k.Key, k => k.Value.ToString()) : new();
        }
        catch { return new(); }
    }

    public static bool Active() => Status().Count > 0;

    public static bool PortInUse(int port = 445)
    {
        try
        {
            using var s = new Socket(AddressFamily.InterNetwork, SocketType.Stream, ProtocolType.Tcp);
            return s.ConnectAsync("127.0.0.1", port).Wait(500) && s.Connected;
        }
        catch { return false; }
    }

    public static List<(string Iface, string Ip)> Addresses() =>
        N.ListIfaces().Select(a => (a.Name, N.Ipv4Cidr(a.Name))).Where(x => x.Item2 != "").Select(x => (x.Name, x.Item2.Split('/')[0])).ToList();

    static string Step(Job job, string label, IList<string> cmd, double timeout = 30, string? input = null)
    {
        job.Emit("• " + label);
        var (rc, o) = N.Sh(cmd, timeout, input);
        if (rc != 0) throw new IOException($"{label} failed: {(o.Trim() != "" ? o.Trim().Split('\n').Last() : $"exit {rc}")}");
        return o;
    }

    static void PrepareRunDir()
    {
        if (Directory.Exists(RunDir)) Directory.Delete(RunDir, true);
        foreach (var sub in new[] { "", "private", "lock", "state", "cache", "ncalrpc" })
        {
            var d = Path.Combine(RunDir, sub);
            Directory.CreateDirectory(d);
            File.SetUnixFileMode(d, UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.UserExecute);
        }
    }

    static void WriteFile(string path, string text, UnixFileMode mode)
    {
        File.WriteAllText(path, text);
        File.SetUnixFileMode(path, mode);
    }

    const UnixFileMode Private = UnixFileMode.UserRead | UnixFileMode.UserWrite;
    const UnixFileMode Public = Private | UnixFileMode.GroupRead | UnixFileMode.OtherRead;

    public static void Start(Job job, UsbPart part, string user, string password, string protocol, string deviceName = "")
    {
        job.Ok = false;
        user = ValidateUser(user); password = ValidatePassword(password);
        if (!Protocols.ContainsKey(protocol)) throw new FormatException("Choose SMB 2.0 or SMB 3.0 minimum");
        var daemon = Smbd() ?? throw new IOException("Samba is not installed: run the installer again (sudo netmon-update --force)");
        var (urc, uid) = N.Sh(new[] { "id", "-u", ServiceUser }, 5);
        var (grc, gid) = N.Sh(new[] { "id", "-g", ServiceUser }, 5);
        if (urc != 0 || grc != 0) throw new IOException($"Account {ServiceUser} is missing: run the installer again");
        uid = uid.Trim(); gid = gid.Trim();
        if (Active()) throw new IOException("Host SMB is already on");
        if (PortInUse()) throw new IOException("Another SMB server is using port 445 (sudo systemctl disable --now smbd)");
        UsbPart current;
        lock (Storage.UsbIoLock)
        {
            current = Capture.UsbPartitions().FirstOrDefault(p => p.Path == part.Path) ?? throw new IOException("Choose a drive prepared with Make USB ready (label PiNetMonUSB)");
            if (!Prepared(current)) throw new IOException("Choose a drive prepared with Make USB ready (label PiNetMonUSB)");
            if (current.Mountpoint != null) Step(job, "Unmount " + current.Mountpoint, new[] { "umount", current.Mountpoint });
            Directory.CreateDirectory(Mount);
            if (N.Sh(new[] { "mountpoint", "-q", Mount }, 5).Rc == 0) N.Sh(new[] { "umount", Mount }, 20);
            var opts = $"uid={uid},gid={gid},fmask=0113,dmask=0002,nodev,nosuid,noexec";
            Step(job, $"Mount {Capture.DriveLabel(current)}", new[] { "mount", "-t", current.FsType, "-o", opts, current.Path, Mount });
            Storage.EjectedPaths.Remove(current.Path);
        }
        try
        {
            var share = Path.Combine(Mount, ShareDir);
            if (new DirectoryInfo(share).LinkTarget != null) throw new IOException("Share is a link on this drive; refusing to publish it");
            Directory.CreateDirectory(share);
            N.Sh(new[] { "chown", $"{uid}:{gid}", share }, 5);   // exFAT/FAT take ownership from the mount options; ext* needs this
            PrepareRunDir();
            var conf = Path.Combine(RunDir, "smb.conf");
            WriteFile(conf, SmbConf(protocol, share, RunDir, NetbiosName(deviceName)), Public);
            WriteFile(Path.Combine(RunDir, "users.map"), $"{ServiceUser} = {user}\n", Private);
            job.Emit("• Set username and password");
            var (rc, o) = N.Sh(new[] { "smbpasswd", "-c", conf, "-s", "-a", ServiceUser }, 20, $"{password}\n{password}\n");
            if (rc != 0) throw new IOException("Could not set the SMB password: " + (o.Trim() != "" ? o.Trim().Split('\n').Last() : "?"));
            job.Emit("• Start SMB server");
            var cmd = new List<string> { daemon, "--foreground", "--no-process-group", "-s", conf };
            int? pid = null;
            if (N.Have("systemd-run"))
            {
                N.Sh(new[] { "systemctl", "stop", Unit }, 15);
                N.Sh(new[] { "systemctl", "reset-failed", Unit }, 5);
                Step(job, "Start pinetmon-smb", new[] { "systemd-run", $"--unit={Unit}", "--collect", "--quiet", "--description=PiNetMon Host SMB share" }.Concat(cmd).ToList(), 15);
            }
            else
            {
                var psi = new ProcessStartInfo(N.Have("setsid") ? "setsid" : cmd[0]) { UseShellExecute = false, RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true };
                foreach (var a in N.Have("setsid") ? cmd : cmd.Skip(1)) psi.ArgumentList.Add(a);
                pid = Process.Start(psi)!.Id;
            }
            var sw = Stopwatch.StartNew();
            while (sw.Elapsed.TotalSeconds < 10 && !PortInUse()) Thread.Sleep(250);
            if (!PortInUse())
            {
                var log = Path.Combine(RunDir, "smbd.log");
                var tail = File.Exists(log) ? File.ReadAllLines(log).LastOrDefault(l => l.Trim() != "") : null;
                throw new IOException("SMB server did not start" + (tail != null ? ": " + tail.Trim() : ""));
            }
            var state = new Dictionary<string, object>
            {
                ["drive"] = current.Path, ["label"] = Capture.DriveLabel(current), ["user"] = user, ["protocol"] = protocol, ["share"] = ShareName, ["mount"] = Mount,
                ["started_at"] = DateTime.Now.ToString("yyyy-MM-dd HH:mm"),
            };
            if (pid != null) state["pid"] = pid.Value;
            WriteFile(StatePath, JsonSerializer.Serialize(state), Public);
        }
        catch { Teardown(); throw; }
        job.Ok = true;
        job.Emit($"✓ Sharing {ShareDir} on {Capture.DriveLabel(current)} as '{user}' ({Protocols[protocol]})", T.GOOD);
    }

    static bool Teardown()
    {
        Dictionary<string, JsonElement> state = new();
        try { state = JsonSerializer.Deserialize<Dictionary<string, JsonElement>>(File.ReadAllText(StatePath)) ?? new(); } catch { }
        if (state.TryGetValue("pid", out var pid) && pid.ValueKind == JsonValueKind.Number) N.Kill(-pid.GetInt32(), N.SIGTERM);
        if (N.Have("systemctl")) N.Sh(new[] { "systemctl", "stop", Unit }, 20);
        N.Sh(new[] { "sync" }, 60);
        bool unmounted = true;
        if (N.Sh(new[] { "mountpoint", "-q", Mount }, 5).Rc == 0)
        {
            var (rc, _) = N.Sh(new[] { "umount", Mount }, 20);
            if (rc != 0) (rc, _) = N.Sh(new[] { "umount", "-l", Mount }, 20);
            unmounted = rc == 0;
        }
        try { if (Directory.Exists(RunDir)) Directory.Delete(RunDir, true); } catch { }   // removes the password database too
        if (state.TryGetValue("drive", out var drive) && unmounted) Storage.EjectedPaths.Add(drive.ToString());
        return unmounted;
    }

    public static void StopShare(Job job)
    {
        job.Ok = false;
        job.Emit("• Stop SMB server and unmount the drive");
        bool ok;
        lock (Storage.UsbIoLock) ok = Teardown();
        job.Ok = true;
        job.Emit(ok ? "✓ Host SMB is off. The drive is safe to remove." : "Host SMB is off; the drive is still busy. Wait, then use Eject.", ok ? T.GOOD : T.WARN);
    }
}
