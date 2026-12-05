using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using PiNetMon.Core;

namespace PiNetMon.Tools;

/// <summary>
/// Wi-Fi heat map survey (heatmap.py): repeated scans at each point, saved as JSON with an offline
/// viewer (heatmap.html). Surveys are kept as JSON objects, exactly the file format.
/// </summary>
public static class Heatmap
{
    public const string SchemaName = "pinetmon.wifisurvey";
    public static readonly string SurveyDir = Path.Combine("PiNetMon", "surveys");
    static string Viewer => Path.Combine(AppContext.BaseDirectory, "assets", "heatmap.html");
    const string ViewerName = "heatmap.html";
    const int MaxSurveyBytes = 4 * 1024 * 1024, MaxEmbeddedBytes = 25 * 1024 * 1024;
    public const int MaxPoints = 400, MaxGrid = 26, MaxRows = 12, MaxCols = 16;
    public static readonly int[] SampleChoices = { 1, 2, 3, 5 };
    public static readonly string[] Orders = { "rows", "snake" };
    const string AutosaveFile = "/var/lib/netmon/survey-autosave.json";

    public static string UtcNow() => Reports.UtcNow();

    // --------------------------------------------------------------------------- grid helpers
    public static string CellLabel(JsonNode? cell) => cell is JsonArray a && a.Count == 2 ? $"{(char)('A' + a[0]!.GetValue<int>())}{a[1]!.GetValue<int>() + 1}" : "";
    public static string CellLabel((int R, int C)? cell) => cell is { } c ? $"{(char)('A' + c.R)}{c.C + 1}" : "";

    public static (int Rows, int Cols)? ParseGrid(string? text)
    {
        text = (text ?? "").Trim().ToLowerInvariant().Replace("×", "x").Replace("*", "x");
        if (text == "") return null;
        var m = Regex.Match(text, @"^(\d{1,2})\s*x\s*(\d{1,2})$");
        if (!m.Success) throw new FormatException("Enter rows x columns, for example 4x6");
        int rows = int.Parse(m.Groups[1].Value), cols = int.Parse(m.Groups[2].Value);
        if (rows < 1 || rows > MaxRows || cols < 1 || cols > MaxCols || rows * cols < 2) throw new FormatException($"Use up to {MaxRows} rows and {MaxCols} columns");
        return (rows, cols);
    }

    public static List<(int R, int C)> WalkCells(int rows, int cols, string order = "rows")
    {
        var outp = new List<(int, int)>();
        for (int r = 0; r < rows; r++)
        {
            var cs = Enumerable.Range(0, cols);
            if (order == "snake" && r % 2 == 1) cs = cs.Reverse();
            outp.AddRange(cs.Select(c => (r, c)));
        }
        return outp;
    }

    public static (int R, int C)? CellOf(JsonNode? n) => n is JsonArray a && a.Count == 2 ? (a[0]!.GetValue<int>(), a[1]!.GetValue<int>()) : null;
    public static (int Rows, int Cols)? GridOf(JsonObject s) => s["grid"] is JsonObject g ? (g["rows"]!.GetValue<int>(), g["cols"]!.GetValue<int>()) : null;
    public static JsonArray Points(JsonObject s) => s["points"] as JsonArray ?? (JsonArray)(s["points"] = new JsonArray());

    /// <summary>Next cell in walk order without a reading, starting after `after`.</summary>
    public static (int R, int C)? NextCell(JsonObject survey, (int, int)? after = null)
    {
        if (GridOf(survey) is not { } g) return null;
        var cells = WalkCells(g.Rows, g.Cols, N.S(survey, "order", "rows"));
        var done = Points(survey).Select(p => CellOf(p?["cell"])).Where(c => c != null).Select(c => c!.Value).ToHashSet();
        int start = after is { } a && cells.Contains(a) ? cells.IndexOf(a) + 1 : 0;
        foreach (var cell in cells.Skip(start).Concat(cells.Take(start)))
            if (!done.Contains(cell)) return cell;
        return null;
    }

    // --------------------------------------------------------------------------- measuring
    public static JsonArray Aggregate(List<List<Bss>> scans)
    {
        var seen = new Dictionary<string, (Bss First, List<double> Sig, string Ssid)>();
        var order = new List<string>();
        foreach (var bss in scans)
            foreach (var b in bss)
            {
                if (b.Signal == null || string.IsNullOrEmpty(b.Bssid)) continue;
                if (!seen.TryGetValue(b.Bssid, out var r)) { r = (b, new List<double>(), b.Ssid); order.Add(b.Bssid); }
                r.Sig.Add(b.Signal.Value);
                if (b.Ssid != "" && r.Ssid == "") r.Ssid = b.Ssid;
                seen[b.Bssid] = r;
            }
        var outp = order.Select(k =>
        {
            var (b, sig, ssid) = seen[k];
            return new JsonObject
            {
                ["bssid"] = b.Bssid, ["ssid"] = ssid, ["freq"] = b.Freq, ["channel"] = b.Channel, ["band"] = b.Band, ["security"] = b.Security, ["std"] = b.Std, ["width"] = b.Width,
                ["signal"] = Math.Round(sig.Average(), 1), ["signal_min"] = sig.Min(), ["signal_max"] = sig.Max(), ["seen"] = sig.Count,
            };
        }).OrderBy(r => -r["signal"]!.GetValue<double>()).ToList();
        return new JsonArray(outp.Select(o => (JsonNode?)o).ToArray());
    }

    public sealed class MeasureJob : N.ThreadJob
    {
        public volatile int Done, Of;
        public JsonObject? Point;
        public MeasureJob(Action<MeasureJob> fn) : base(_ => { }, false) { Start(_ => fn(this)); }
    }

    /// <summary>Scan `samples` times and return a point (without number or cell).</summary>
    public static JsonObject Measure(MeasureJob job, string iface, int samples, double pause = 0.5)
    {
        var scans = new List<List<Bss>>(); var errors = new List<string>();
        job.Done = 0; job.Of = samples;
        for (int i = 0; i < samples; i++)
        {
            if (job.Cancel) throw new OperationCanceledException("Survey point cancelled");
            var (bss, err) = WifiTool.Scan(iface, true);
            if (err != null && bss.Count == 0) errors.Add(err); else scans.Add(bss);
            job.Done = i + 1;
            if (pause > 0 && i + 1 < samples) Thread.Sleep((int)(pause * 1000));
        }
        if (scans.Count == 0) throw new IOException("Wi-Fi scan failed: " + (errors.Count > 0 ? errors[^1] : "no results"));
        JsonObject? connected = null;
        try
        {
            var lk = WifiTool.Link(iface);
            if (lk.Connected) connected = new JsonObject { ["bssid"] = lk.Bssid, ["ssid"] = lk.Ssid, ["signal"] = lk.Signal, ["freq"] = lk.Freq, ["tx_rate"] = lk.TxRate };
        }
        catch (IOException) { }
        return new JsonObject { ["at"] = UtcNow(), ["scans"] = scans.Count, ["connected"] = connected, ["readings"] = Aggregate(scans) };
    }

    // --------------------------------------------------------------------------- survey model
    public static JsonObject NewSurvey(string name, string deviceName, string iface, int samples = 3, (int, int)? grid = null, string order = "rows", Dictionary<string, object?>? adapter = null)
    {
        if (!SampleChoices.Contains(samples)) throw new FormatException("Unsupported samples per point");
        if (!Orders.Contains(order)) throw new FormatException("Unsupported walk order");
        var nm = string.Join(' ', (name ?? "").Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries));
        nm = nm[..Math.Min(60, nm.Length)];
        var ad = adapter != null ? JsonSerializer.SerializeToNode(adapter)!.AsObject() : new JsonObject();
        ad["iface"] = iface;
        return new JsonObject
        {
            ["schema"] = SchemaName, ["schema_version"] = 1, ["id"] = Guid.NewGuid().ToString("N"), ["name"] = nm == "" ? "Wi-Fi survey" : nm,
            ["device_name"] = deviceName ?? "", ["app_version"] = UI.App.Version, ["created_at"] = UtcNow(), ["updated_at"] = UtcNow(),
            ["adapter"] = ad, ["samples_per_point"] = samples, ["order"] = order,
            ["grid"] = grid is { } g ? new JsonObject { ["rows"] = g.Item1, ["cols"] = g.Item2 } : null, ["points"] = new JsonArray(),
        };
    }

    public static JsonObject AddPoint(JsonObject survey, JsonObject point, (int R, int C)? cell = null)
    {
        var pts = Points(survey);
        if (pts.Count >= MaxPoints) throw new FormatException($"A survey holds up to {MaxPoints} points");
        int n = pts.Select(p => p!["n"]!.GetValue<int>()).DefaultIfEmpty(0).Max() + 1;
        if (cell is { } c)
            foreach (var p in pts.Where(p => CellOf(p?["cell"]) == c).ToList()) pts.Remove(p);
        var np = point.DeepClone().AsObject();
        np["n"] = n;
        np["cell"] = cell is { } cc ? new JsonArray(cc.R, cc.C) : null;
        pts.Add(np);
        survey["updated_at"] = UtcNow();
        return np;
    }

    public static void RemoveLast(JsonObject survey)
    {
        var pts = Points(survey);
        if (pts.Count > 0) { pts.RemoveAt(pts.Count - 1); survey["updated_at"] = UtcNow(); }
    }

    public static List<string> Ssids(JsonObject survey)
    {
        var best = new Dictionary<string, double>();
        foreach (var p in Points(survey))
            foreach (var r in p!["readings"]!.AsArray())
            {
                var s = N.S(r, "ssid");
                if (s != "") best[s] = Math.Max(best.GetValueOrDefault(s, -200), r!["signal"]!.GetValue<double>());
            }
        return best.OrderBy(kv => -kv.Value).Select(kv => kv.Key).ToList();
    }

    public static double? BestSignal(JsonNode point, string? ssid = null)
    {
        var values = point["readings"]!.AsArray().Where(r => ssid == null || N.S(r, "ssid") == ssid).Select(r => r!["signal"]!.GetValue<double>()).ToList();
        return values.Count > 0 ? values.Max() : null;
    }

    /// <summary>AP channels the scanning adapter could not hear (from the survey's adapter record).</summary>
    public static List<int> BlockedChannels(JsonNode? adapter, string band = "5 GHz")
    {
        if (adapter?["unscannable"] is JsonObject u) return (u[band] as JsonArray)?.Select(x => x!.GetValue<int>()).OrderBy(x => x).ToList() ?? new();
        var ch = adapter?["channels"]?[band]?["disabled"] as JsonArray;
        return ch?.Select(x => x!.GetValue<int>()).Where(c => WifiTool.ApChannels5.Contains(c)).OrderBy(x => x).ToList() ?? new();
    }

    public static string ScanGapNote(JsonNode? adapter)
    {
        var blocked = BlockedChannels(adapter);
        if (blocked.Count == 0) return "";
        var country = N.S(adapter, "country");
        var why = N.S(adapter, "unscannable_reason") == "firmware" ? "radio firmware skips them" : $"country {(country == "" ? "?" : country)}";
        return $"{N.S(adapter, "iface", "Adapter")} cannot scan 5 GHz ch {WifiTool.ChannelRanges(blocked)} ({why}): APs there will be missed";
    }

    public static JsonObject ValidateSurvey(JsonObject s)
    {
        if (N.S(s, "schema") != SchemaName || s["schema_version"]?.GetValue<int>() != 1) throw new FormatException("Unsupported PiNetMon survey format");
        if (!Regex.IsMatch(N.S(s, "id"), "^[0-9a-f]{32}$")) throw new FormatException("Survey ID is invalid");
        if (s["points"] is not JsonArray pts || pts.Count > MaxPoints) throw new FormatException("Survey points are invalid");
        if (s["grid"] is JsonNode g && g is not null)
        {
            if (g is not JsonObject go || go["rows"]?.GetValue<int>() is not (>= 1 and <= MaxGrid) || go["cols"]?.GetValue<int>() is not (>= 1 and <= MaxGrid))
                throw new FormatException("Survey grid is invalid");
        }
        foreach (var p in pts)
            if (p?["readings"] is not JsonArray || p["n"] is not JsonValue nv || !nv.TryGetValue<int>(out _)) throw new FormatException("Survey point is invalid");
        return s;
    }

    // --------------------------------------------------------------------------- storage
    static string FileName(JsonObject s)
    {
        var name = Regex.Replace(N.S(s, "name"), "[^A-Za-z0-9_-]+", "-").Trim('-');
        name = name[..Math.Min(45, name.Length)];
        var stamp = Regex.Replace(N.S(s, "created_at"), "[^0-9TZ]", "");
        return $"{stamp}_{(name == "" ? "Survey" : name)}_{N.S(s, "id")}.json";
    }

    public static (List<JsonObject>, List<string>) LoadSurveys(string root)
    {
        var directory = Reports.Inside(root, SurveyDir);
        var surveys = new List<JsonObject>(); var warnings = new List<string>();
        long used = 0;
        if (!Directory.Exists(directory)) return (surveys, warnings);
        foreach (var path in Directory.GetFiles(directory, "*.json").OrderByDescending(p => p, StringComparer.Ordinal))
        {
            try
            {
                var fi = new FileInfo(path);
                if (fi.LinkTarget != null || fi.Length > MaxSurveyBytes) throw new FormatException("symlink or file exceeds 4 MB");
                var data = File.ReadAllBytes(path);
                if (used + data.Length > MaxEmbeddedBytes) { warnings.Add("Viewer snapshot limit reached. Open the other JSON files directly."); break; }
                surveys.Add(ValidateSurvey(JsonNode.Parse(data)!.AsObject()));
                used += data.Length;
            }
            catch (Exception e) when (e is IOException or FormatException or JsonException or InvalidOperationException) { warnings.Add(Path.GetFileName(path) + ": " + e.Message); }
        }
        return (surveys, warnings);
    }

    public static string RefreshViewer(string root)
    {
        if (!Directory.Exists(root)) throw new IOException("Storage is not available");
        var (surveys, warnings) = LoadSurveys(root);
        var payload = Reports.EmbedJson(new JsonObject
        {
            ["viewer_version"] = 1,
            ["surveys"] = new JsonArray(surveys.Select(s => (JsonNode?)s).ToArray()),
            ["warnings"] = new JsonArray(warnings.Select(w => (JsonNode?)w).ToArray()),
        });
        var document = System.Text.Encoding.UTF8.GetBytes(File.ReadAllText(Viewer).Replace("__PINETMON_SURVEYS__", payload));
        var target = Reports.Inside(root, ViewerName);
        if (new FileInfo(target).LinkTarget != null || !File.Exists(target) || !File.ReadAllBytes(target).SequenceEqual(document)) Reports.Atomic(target, document);
        return target;
    }

    public static (string Path, string Viewer) SaveSurvey(string root, JsonObject survey)
    {
        ValidateSurvey(survey);
        var data = System.Text.Encoding.UTF8.GetBytes(survey.ToJsonString(new JsonSerializerOptions { WriteIndented = true, Encoder = System.Text.Encodings.Web.JavaScriptEncoder.Default }));
        if (data.Length > MaxSurveyBytes) throw new FormatException("Survey exceeds 4 MB");
        var directory = Reports.Inside(root, SurveyDir);
        var existing = Directory.Exists(directory) ? Directory.GetFiles(directory, $"*_{N.S(survey, "id")}.json") : Array.Empty<string>();
        if (existing.Any(p => new FileInfo(p).LinkTarget != null) || existing.Length > 1) throw new FormatException("Conflicting survey ID on this drive");
        var path = existing.Length > 0 ? existing[0] : Reports.Inside(root, Path.Combine(SurveyDir, FileName(survey)));
        Reports.Atomic(path, data);
        return (path, RefreshViewer(root));
    }

    public static string LocalRoot()
    {
        try { Directory.CreateDirectory(Reports.LocalRoot); return Reports.LocalRoot; }
        catch (UnauthorizedAccessException)
        {
            var r = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".local/share/netmon/report-library");
            Directory.CreateDirectory(r);
            return r;
        }
    }

    public static (string, string) SaveToDestination(JsonObject survey, JsonObject destination)
    {
        var kind = N.S(destination, "kind");
        if (kind == "usb") return Reports.WithUsbVolume(UsbPart.FromJson(destination), root => SaveSurvey(root, survey));
        if (kind != "local") throw new FormatException("Select where to save the survey");
        return SaveSurvey(LocalRoot(), survey);
    }

    public static bool HasSurveys(string root)
    {
        try { var d = Reports.Inside(root, SurveyDir); return Directory.Exists(d) && Directory.GetFiles(d, "*.json").Length > 0; }
        catch { return false; }
    }

    // --------------------------------------------------------------------------- autosave
    static string AutosavePath()
    {
        try { Directory.CreateDirectory(Path.GetDirectoryName(AutosaveFile)!); if (new DirectoryInfo(Path.GetDirectoryName(AutosaveFile)!).Exists) { using (File.Open(Path.Combine(Path.GetDirectoryName(AutosaveFile)!, ".w"), FileMode.OpenOrCreate)) { } File.Delete(Path.Combine(Path.GetDirectoryName(AutosaveFile)!, ".w")); return AutosaveFile; } }
        catch { }
        var p = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".local/share/netmon/survey-autosave.json");
        Directory.CreateDirectory(Path.GetDirectoryName(p)!);
        return p;
    }

    public static void Autosave(JsonObject survey, string? path = null) => Reports.Atomic(path ?? AutosavePath(), System.Text.Encoding.UTF8.GetBytes(survey.ToJsonString()));

    public static JsonObject? LoadAutosave(string? path = null)
    {
        try
        {
            var s = ValidateSurvey(JsonNode.Parse(File.ReadAllText(path ?? AutosavePath()))!.AsObject());
            return Points(s).Count > 0 ? s : null;
        }
        catch { return null; }
    }

    public static void ClearAutosave(string? path = null) { try { File.Delete(path ?? AutosavePath()); } catch { } }
}
