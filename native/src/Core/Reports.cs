using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using Capture = PiNetMon.Tools.Capture;
using PiNetMon.Tools;

namespace PiNetMon.Core;

/// <summary>Counter with most_common(), as collections.Counter.</summary>
public sealed class Counter<TK> : Dictionary<TK, long> where TK : notnull
{
    public void Inc(TK k, long n = 1) => this[k] = this.GetValueOrDefault(k) + n;
    public long Get(TK k) => this.GetValueOrDefault(k);
    public List<(TK Key, long Count)> MostCommon(int n = int.MaxValue) =>
        this.OrderByDescending(kv => kv.Value).Take(n).Select(kv => (kv.Key, kv.Value)).ToList();
}

/// <summary>Versioned JSON reports and a portable, self-contained offline USB reader (reports.py).</summary>
public static class Reports
{
    public const string Schema = "pinetmon.report";
    public const int ReaderVersion = 1;
    static readonly HashSet<string> Statuses = new() { "pass", "fail", "warning", "unknown", "skipped", "cancelled" };
    const int MaxReportBytes = 2 * 1024 * 1024, MaxEmbeddedBytes = 25 * 1024 * 1024, MaxEmbeddedReports = 500;
    public static string Template => Path.Combine(AppContext.BaseDirectory, "assets", "reportreader.html");
    public const string LocalRoot = "/var/lib/netmon/report-library";
    public static readonly string ReportDir = Path.Combine("PiNetMon", "reports");
    public const string PrivateMounts = "/run/netmon/report-usb";

    static string? Str(JsonNode? n) => n is JsonValue v && v.TryGetValue<string>(out var s) ? s : null;

    public static JsonObject ValidateReport(JsonObject report)
    {
        if (Str(report["schema"]) != Schema || report["schema_version"] is not JsonValue sv || !sv.TryGetValue<int>(out var ver) || ver != 1)
            throw new FormatException("Unsupported PiNetMon report format");
        foreach (var key in new[] { "id", "site", "outlet", "started_at", "finished_at" })
            if (Str(report[key]) == null) throw new FormatException("Missing report field: " + key);
        if (!Regex.IsMatch(Str(report["id"])!, "^[a-f0-9]{32}$")) throw new FormatException("Invalid report ID");
        foreach (var key in new[] { "started_at", "finished_at" })
            if (!DateTimeOffset.TryParse(Str(report[key])!.Replace("Z", "+00:00"), out _) || !Regex.IsMatch(Str(report[key])!, @"(Z|[+-]\d\d:\d\d)$"))
                throw new FormatException("Report timestamps require a timezone");
        if (!Statuses.Contains(Str(report["status"]) ?? "") || report["checks"] is not JsonArray checks) throw new FormatException("Invalid report results");
        if (report["device"] is not JsonObject || report["adapter"] is not JsonObject adapter) throw new FormatException("Invalid device or adapter details");
        if (Str(adapter["name"]) == null) throw new FormatException("Missing adapter name");
        foreach (var key in new[] { "profile", "notes", "technician", "local_timezone" })
            if (report[key] != null && Str(report[key]) == null) throw new FormatException("Invalid report field: " + key);
        foreach (var c in checks)
        {
            if (c is not JsonObject co || !Statuses.Contains(Str(co["status"]) ?? "") || Str(co["name"]) == null || !co.ContainsKey("value")) throw new FormatException("Invalid report check");
            foreach (var key in new[] { "detail", "evidence" })
                if (co[key] != null && Str(co[key]) == null) throw new FormatException("Invalid check " + key);
        }
        var pending = new Stack<JsonNode?>();
        pending.Push(report);
        while (pending.Count > 0)
        {
            var item = pending.Pop();
            if (item is JsonObject o)
            {
                foreach (var kv in o)
                {
                    if (kv.Key.ToLowerInvariant() is "password" or "wifi_password" or "psk" or "passphrase" or "secret") throw new FormatException("Credential fields are not permitted in reports");
                    pending.Push(kv.Value);
                }
            }
            else if (item is JsonArray a) foreach (var x in a) pending.Push(x);
        }
        return report;
    }

    public static string UtcNow() => DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ss") + "Z";

    public static JsonObject NewReport(string site, string outlet, string deviceName, JsonObject adapter, string profile, string notes = "", string technician = "") => new()
    {
        ["schema"] = Schema, ["schema_version"] = 1, ["id"] = Guid.NewGuid().ToString("N"), ["site"] = site, ["outlet"] = outlet,
        ["started_at"] = UtcNow(), ["finished_at"] = UtcNow(), ["duration_seconds"] = 0, ["status"] = "unknown", ["clock_synchronised"] = null,
        ["local_timezone"] = TimeZoneInfo.Local.StandardName,
        ["device"] = new JsonObject { ["name"] = deviceName == "" ? "PiNetMon" : deviceName, ["version"] = UI.App.Version },
        ["adapter"] = adapter, ["profile"] = profile, ["notes"] = notes, ["technician"] = technician, ["checks"] = new JsonArray(),
    };

    public static string Inside(string root, string relative)
    {
        var r = Path.GetFullPath(root);
        var p = Path.GetFullPath(Path.Combine(r, relative));
        var real = File.Exists(p) || Directory.Exists(p) ? (new FileInfo(p).ResolveLinkTarget(true)?.FullName ?? p) : p;
        if (!real.StartsWith(r.TrimEnd('/') + "/") && real != r) throw new IOException("Report path points outside the selected storage");
        return p;
    }

    public static void Atomic(string path, byte[] data)
    {
        var dir = Path.GetDirectoryName(path)!;
        Directory.CreateDirectory(dir);
        var tmp = Path.Combine(dir, $".pinetmon-{Guid.NewGuid():N}");
        try
        {
            using (var fs = new FileStream(tmp, FileMode.CreateNew, FileAccess.Write))
            {
                fs.Write(data);
                fs.Flush(true);
            }
            try { File.SetUnixFileMode(tmp, UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.GroupRead | UnixFileMode.OtherRead); } catch { }
            File.Move(tmp, path, true);
        }
        finally { if (File.Exists(tmp)) File.Delete(tmp); }
    }

    static bool IsLink(string p) { try { return new FileInfo(p).LinkTarget != null; } catch { return false; } }

    public static (List<JsonObject>, List<string>) LoadReports(string root)
    {
        var directory = Inside(root, ReportDir);
        var reports = new List<JsonObject>(); var warnings = new List<string>();
        long used = 0;
        if (!Directory.Exists(directory)) return (reports, warnings);
        foreach (var path in Directory.GetFiles(directory, "*.json").OrderByDescending(p => p, StringComparer.Ordinal))
        {
            try
            {
                if (IsLink(path) || new FileInfo(path).Length > MaxReportBytes) throw new FormatException("symlink or file exceeds 2 MB");
                var data = File.ReadAllBytes(path);
                var report = ValidateReport(JsonNode.Parse(data)!.AsObject());
                if (reports.Count >= MaxEmbeddedReports || used + data.Length > MaxEmbeddedBytes)
                {
                    warnings.Add("Reader snapshot limit reached. Open JSON files or the reports folder to read more.");
                    break;
                }
                reports.Add(report);
                used += data.Length;
            }
            catch (Exception e) when (e is IOException or FormatException or JsonException or InvalidOperationException or UnauthorizedAccessException)
            { warnings.Add(Path.GetFileName(path) + ": " + e.Message); }
        }
        return (reports, warnings);
    }

    static readonly JsonSerializerOptions Compact = new() { Encoder = System.Text.Encodings.Web.JavaScriptEncoder.Default };

    /// <summary>JSON for embedding in a reader page (ASCII only, '&lt;' escaped).</summary>
    public static string EmbedJson(JsonNode node) => node.ToJsonString(Compact).Replace("<", "\\u003c");

    public static string RefreshReader(string root)
    {
        if (!Directory.Exists(root)) throw new IOException("Storage is not available");
        var (reports, warnings) = LoadReports(root);
        var payload = EmbedJson(new JsonObject
        {
            ["reader_version"] = ReaderVersion,
            ["reports"] = new JsonArray(reports.Select(r => (JsonNode?)r.DeepClone()).ToArray()),
            ["warnings"] = new JsonArray(warnings.Select(w => (JsonNode?)w).ToArray()),
        });
        var document = System.Text.Encoding.UTF8.GetBytes(File.ReadAllText(Template).Replace("__PINETMON_DATA__", payload));
        var target = Inside(root, "reportreader.html");
        if (IsLink(target) || !File.Exists(target) || !File.ReadAllBytes(target).SequenceEqual(document)) Atomic(target, document);
        return target;
    }

    public sealed class ReaderUpdateException : IOException
    {
        public readonly string SavedPath;
        public ReaderUpdateException(string path, Exception e) : base("JSON saved; reader refresh failed: " + e.Message) { SavedPath = path; }
    }

    static readonly JsonSerializerOptions Indented = new() { WriteIndented = true, Encoder = System.Text.Encodings.Web.JavaScriptEncoder.Default };

    public static string SaveReport(string root, JsonObject report)
    {
        ValidateReport(report);
        var data = System.Text.Encoding.UTF8.GetBytes(report.ToJsonString(Indented));
        if (data.Length > MaxReportBytes) throw new FormatException("Report exceeds 2 MB");
        string Clean(string s, int n, string dflt) { var c = Regex.Replace(s, "[^A-Za-z0-9_-]+", "-").Trim('-'); c = c[..Math.Min(n, c.Length)]; return c == "" ? dflt : c; }
        var site = Clean(Str(report["site"])!, 45, "Site");
        var outlet = Clean(Str(report["outlet"])!, 35, "Outlet");
        var stamp = Regex.Replace(Str(report["started_at"])!, "[^0-9TZ]", "");
        var id = Str(report["id"])!;
        var path = Inside(root, Path.Combine(ReportDir, $"{stamp}_{site}_{outlet}_{id}.json"));
        var dir = Path.GetDirectoryName(path)!;
        var existing = Directory.Exists(dir) ? Directory.GetFiles(dir, $"*_{id}.json") : Array.Empty<string>();
        if (existing.Length > 0)
        {
            path = existing[0];
            if (IsLink(path) || existing.Length > 1) throw new FormatException("Conflicting report ID in this library");
        }
        if (File.Exists(path)) { if (!File.ReadAllBytes(path).SequenceEqual(data)) throw new FormatException("A different report already has this ID"); }
        else Atomic(path, data);
        try { RefreshReader(root); }
        catch (Exception e) when (e is IOException or FormatException) { throw new ReaderUpdateException(path, e); }
        return path;
    }

    /// <summary>Use an existing mount, or mount privately and unmount only our own mount.</summary>
    public static T WithUsbVolume<T>(UsbPart part, Func<string, T> body)
    {
        lock (Storage.UsbIoLock)
        {
            var current = Capture.UsbPartitions().FirstOrDefault(p => p.Path == part.Path && p.Label == part.Label && p.FsType == part.FsType)
                ?? throw new IOException("Selected USB drive is no longer available");
            var existing = current.Mountpoint;
            bool owned = existing != null && existing.StartsWith(PrivateMounts + "/");
            if (existing != null && !owned) return body(existing);
            var mount = owned ? existing! : Path.Combine(PrivateMounts, Path.GetFileName(part.Path));
            if (!owned)
            {
                Directory.CreateDirectory(mount);
                if (N.Sh(new[] { "mountpoint", "-q", mount }, 5).Rc == 0) throw new IOException("Report mount is already in use");
                var (rc, o) = N.Sh(new[] { "mount", "-o", "nodev,nosuid,noexec", part.Path, mount }, 10);
                if (rc != 0) throw new IOException("USB mount failed: " + Tail(o.Trim(), 150));
            }
            bool done = false;
            try { var result = body(mount); done = true; return result; }
            finally
            {
                var (rc, o) = N.Sh(new[] { "umount", mount }, 10);
                // Only report the unmount when the work itself succeeded; otherwise keep the real error.
                if (rc != 0 && done) throw new IOException("USB is still mounted; use Eject before removal: " + Tail(o.Trim(), 100));
            }
        }
    }

    public static string Tail(string s, int n) => s.Length > n ? s[^n..] : s;

    public static string SaveToDestination(JsonObject report, JsonObject destination)
    {
        var kind = Str(destination["kind"]);
        if (kind == "usb")
            return WithUsbVolume(UsbPart.FromJson(destination), root => SaveReport(root, report));
        if (kind != "local") throw new FormatException("Select a report destination");
        string root = LocalRoot;
        try { Directory.CreateDirectory(root); }
        catch (UnauthorizedAccessException)
        {
            root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".local/share/netmon/report-library");
            Directory.CreateDirectory(root);
        }
        var directory = Inside(root, ReportDir);
        if (Directory.Exists(directory) && Directory.GetFiles(directory, "*.json").Where(p => !IsLink(p)).Sum(p => new FileInfo(p).Length) >= 100L * 1024 * 1024)
            throw new IOException("Local report library reached 100 MB. Copy/archive reports or choose USB.");
        return SaveReport(root, report);
    }

    /// <summary>Install/refresh the readers once per insertion; retry failed writes later.</summary>
    public sealed class UsbReaderWatcher
    {
        volatile bool stopped;
        readonly HashSet<(string, string, long)> seen = new();

        public void Start() => new Thread(Run) { IsBackground = true, Name = "usb-reader" }.Start();
        public void Stop() => stopped = true;

        void Poll()
        {
            lock (Storage.UsbIoLock)
            {
                var parts = Capture.UsbPartitions();
                Storage.EjectedPaths.IntersectWith(parts.Select(p => p.Path));
                var present = parts.Select(p => (p.Path, p.Label, p.Size)).ToHashSet();
                seen.IntersectWith(present);
                foreach (var part in parts)
                {
                    var key = (part.Path, part.Label, part.Size);
                    if (seen.Contains(key) || Storage.EjectedPaths.Contains(part.Path) || part.Mountpoint == Capture.MountPoint) continue;
                    if (part.FsType is not ("vfat" or "exfat" or "ntfs" or "ext2" or "ext3" or "ext4")) continue;
                    try
                    {
                        WithUsbVolume(part, root =>
                        {
                            RefreshReader(root);
                            if (Heatmap.HasSurveys(root)) Heatmap.RefreshViewer(root);
                            if (CapReader.HasCaptures(root)) CapReader.RefreshReader(root);
                            return true;
                        });
                        seen.Add(key);
                    }
                    catch (Exception e) when (e is IOException or FormatException) { Console.WriteLine($"netmon: USB reader update: {e.Message}"); }
                }
            }
        }

        void Run()
        {
            while (!stopped)
            {
                try { Poll(); } catch (Exception e) { Console.WriteLine($"netmon: USB reader watcher: {e.Message}"); }
                for (int i = 0; i < 50 && !stopped; i++) Thread.Sleep(100);
            }
        }
    }
}
