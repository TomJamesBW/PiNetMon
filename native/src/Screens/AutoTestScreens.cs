using System.Text.Json.Nodes;
using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.Tools;
using PiNetMon.UI;
using Capture = PiNetMon.Tools.Capture;

namespace PiNetMon.Screens;

public sealed record Choice(string Label, string Detail = "", object? Value = null);

public class ChoiceScreen : Screen
{
    protected List<Choice> Choices;
    protected readonly Action<object?>? OnSelect;
    protected ListView<Choice> List = null!;

    public ChoiceScreen(App app, string title, List<Choice> choices, Action<object?>? onSelect) : base(app)
    {
        Title = title; Choices = choices; OnSelect = onSelect;
    }

    protected override void Build()
    {
        List = Add(new ListView<Choice>(new R(M, Hdr + M, W - 2 * M, H - Hdr - 2 * M), 64, Row, Select, "No choices available"));
        List.SetItems(Choices);
    }

    void Row(R r, Choice item, bool pressed)
    {
        Ui.C.Card(r, 8, pressed ? T.PANEL2 : T.PANEL);
        Ui.Text(item.Label, r.X + 10, r.Y + 8, 15, T.FG, true, maxW: r.W - 20);
        Ui.Text(item.Detail, r.X + 10, r.Y + 33, 11, T.DIM, maxW: r.W - 20);
    }

    protected virtual void Select(Choice item)
    {
        App.Pop();
        OnSelect?.Invoke(item.Value);
    }

    protected void SetChoices(List<Choice> c) { Choices = c; List.SetItems(c); }
}

public static class AutoTestUi
{
    public static List<Choice> StorageChoices()
    {
        var o = new List<Choice> { new("On device", "Saved locally; no USB required", new JsonObject { ["kind"] = "local" }) };
        foreach (var p in Capture.UsbPartitions())
            o.Add(new("USB: " + Capture.DriveLabel(p), $"{p.Path} · {p.FsType} · {Capture.Human(p.Size)}", p.ToJson()));
        return o;
    }

    public static string? WifiPassword(App app, JsonObject profile) =>
        app.AutotestWifiCredentials.TryGetValue(N.S(profile, "id"), out var c) && c.Ssid == N.S(profile, "wifi_ssid") ? c.Password : null;

    public static void RememberWifiPassword(App app, JsonObject profile, string password) =>
        app.AutotestWifiCredentials[N.S(profile, "id")] = (N.S(profile, "wifi_ssid"), password);

    /// <summary>Give cancellation/recovery/report writes a bounded normal-exit grace period.</summary>
    public static bool FinishJobs(App app, double timeout = 30)
    {
        var jobs = app.AutotestJobs.Where(j => j.Running).ToList();
        foreach (var j in jobs) j.Stop();
        var until = DateTime.UtcNow.AddSeconds(timeout);
        while (jobs.Any(j => j.Running) && DateTime.UtcNow < until) Thread.Sleep(100);
        return !jobs.Any(j => j.Running);
    }

    public static void Track(App app, N.JobBase job)
    {
        app.AutotestJobs.RemoveAll(j => !j.Running);
        app.AutotestJobs.Add(job);
    }
}

public sealed class AutoTestScreen : Screen
{
    string message = "Date/time automatic · clock checked during test";
    readonly Dictionary<string, Button> buttons = new();
    N.ThreadJob? ejectJob;
    volatile string ejectMessage = "";

    public AutoTestScreen(App app) : base(app) { Title = "AutoTest"; }

    protected override void Build()
    {
        var specs = new (string, string, Action)[]
        {
            ("site", "Site", EditSite), ("outlet", "Outlet / location", EditOutlet), ("adapter", "Test adapter", ChooseAdapter),
            ("profile", "Test profile", ChooseProfile), ("storage", "Reports / storage", ChooseStorage), ("notes", "Technician / notes", EditNotes),
        };
        int gap = 6, top = Hdr + 6, cols = Portrait ? 1 : 2, rows = (specs.Length + cols - 1) / cols;
        int width = (W - (cols + 1) * gap) / cols, height = (H - top - 66 - (rows - 1) * gap) / rows;
        for (int i = 0; i < specs.Length; i++)
            buttons[specs[i].Item1] = Add(new Button(new R(gap + (i % cols) * (width + gap), top + (i / cols) * (height + gap), width, height), specs[i].Item2, specs[i].Item3, sub: " ", fontSize: 15));
        int y = H - 42;
        var run = Add(new Button(new R(6, y, W / 2 - 9, 36), "Run AutoTest", Start, "primary", fontSize: 15) { Icon = "play" });
        int w2 = (W - W / 2 - 15) / 2;
        Add(new Button(new R(W / 2, y, w2, 36), "Profile", EditProfile, fontSize: 13));
        Add(new Button(new R(W / 2 + w2 + 6, y, w2, 36), "Eject", Eject, fontSize: 13) { Icon = "eject" });
        Refresh();
    }

    JsonObject Profile()
    {
        var all = AutoTest.Profiles(Cfg);
        return all.FirstOrDefault(p => N.S(p, "id") == Cfg.Str("autotest_profile")) ?? all[0];
    }

    void Refresh()
    {
        var b = buttons;
        var site = Cfg.Str("autotest_site"); b["site"].Sub = site != "" ? site : "tap to enter";
        var outlet = Cfg.Str("autotest_outlet"); b["outlet"].Sub = outlet != "" ? outlet : "not entered";
        var selected = Cfg.Str("autotest_interface", "auto");
        b["adapter"].Sub = selected is "auto" or "" ? $"Auto ({App.Iface})" : selected;
        b["profile"].Sub = N.S(Profile(), "name");
        var dest = Cfg.Get("autotest_storage") as JsonObject;
        b["storage"].Sub = dest == null || N.S(dest, "kind", "local") == "local" ? "On device" : "USB: " + (N.S(dest, "label") != "" ? N.S(dest, "label") : N.S(dest, "path"));
        var tech = Cfg.Str("autotest_technician"); var notes = Cfg.Str("autotest_notes");
        b["notes"].Sub = tech != "" ? tech : notes != "" ? notes : "optional";
    }

    public override void OnResume() => Refresh();

    void Edit(string key, string title, bool allowEmpty = false) => Keyboard(title, Cfg.Str(key), v => { Cfg.Set(key, v.Trim()); Refresh(); }, allowEmpty);

    void EditSite() => Edit("autotest_site", "Site name");
    public void EditOutlet() => Edit("autotest_outlet", "Outlet / location", true);

    void EditNotes()
    {
        string Or(string v) => v != "" ? v : "Optional";
        var choices = new List<Choice>
        {
            new("Technician", Or(Cfg.Str("autotest_technician")), ("autotest_technician", "Technician")),
            new("Job notes", Or(Cfg.Str("autotest_notes")), ("autotest_notes", "Job notes")),
        };
        if (App.AutotestLastReport != null) choices.Add(new("Last AutoTest", "Review or save the retained result", "last"));
        App.Push(new ChoiceScreen(App, "Job details", choices, v =>
        {
            if (v is "last") App.Push(AutoTestResultsScreen.FromReport(App, App.AutotestLastReport!));
            else if (v is (string key, string title)) Edit(key, title, true);
        }));
    }

    void ChooseAdapter()
    {
        var choices = new List<Choice> { new("Auto / selected interface", "Frozen to a specific adapter when the run starts", "auto") };
        foreach (var a in N.ListIfaces())
        {
            var link = N.Link(a.Name);
            choices.Add(new($"{a.Label} · {a.Name}", (link.Carrier ? "Link up" : "No link") + (a.Product != "" ? " · " + a.Product : ""), a.Name));
        }
        App.Push(new ChoiceScreen(App, "Test adapter", choices, v => Setting("autotest_interface", (string)v!)));
    }

    void Setting(string key, JsonNode? value) { Cfg.Set(key, value); Refresh(); }

    void ChooseProfile()
    {
        var choices = AutoTest.Profiles(Cfg).Select(p => new Choice(N.S(p, "name"), $"{AutoTest.CheckList(p).Count} checks · tap Profile to edit expectations", N.S(p, "id"))).ToList();
        choices.Add(new("Import from USB…", "Profiles made with AutoTest-ProfileCreator.html", null));
        App.Push(new ChoiceScreen(App, "Test profile", choices, v =>
        {
            if (v == null) { App.Push(new ProfileImportScreen(App, Imported)); return; }
            Setting("autotest_profile", (string)v);
            var p = Profile();
            if (AutoTest.CheckList(p).Contains("wifi_connect") && N.S(p, "wifi_ssid") == "") App.Push(new ProfileScreen(App, p));
        }));
    }

    void ChooseStorage()
    {
        var choices = AutoTestUi.StorageChoices();
        choices.Add(new("Browse saved reports", "Review or copy a local report to USB", new JsonObject { ["kind"] = "browse" }));
        App.Push(new ChoiceScreen(App, "Reports / storage", choices, v =>
        {
            var o = (JsonObject)v!;
            if (N.S(o, "kind") == "browse") App.Push(new ReportLibraryScreen(App));
            else Setting("autotest_storage", o.DeepClone());
        }));
    }

    void EditProfile() => App.Push(new ProfileScreen(App, Profile()));

    void Imported(string msg) { message = msg; Refresh(); }

    void Start()
    {
        if (App.AutotestJobs.Any(j => j.Running)) { message = "Previous AutoTest/report is still finishing. Please wait."; return; }
        if (Cfg.Str("autotest_site").Trim() == "") { message = "Enter the site name before starting."; return; }
        JsonObject profile;
        try { profile = AutoTest.ValidateProfile(Profile()); }
        catch (FormatException e) { message = e.Message; return; }
        var iface = Cfg.Str("autotest_interface", "auto");
        if (iface is "auto" or "") iface = App.Iface;
        var adapter = N.ListIfaces().FirstOrDefault(a => a.Name == iface);
        if (adapter == null) { message = "Selected adapter is unavailable. Choose Test adapter."; return; }
        string? password = null;
        if (AutoTest.CheckList(profile).Contains("wifi_connect"))
        {
            if (adapter.Kind != "wifi") { message = "This profile requires a Wi-Fi test adapter."; return; }
            password = AutoTestUi.WifiPassword(App, profile);
            try { AutoTest.ValidateWifiPassword(profile, password); }
            catch (FormatException)
            {
                Keyboard("Wi-Fi password (session only)", "", v =>
                {
                    try { AutoTest.ValidateWifiPassword(profile, v); }
                    catch (FormatException e) { message = e.Message; return; }
                    AutoTestUi.RememberWifiPassword(App, profile, v);
                    Start();
                }, allowEmpty: true, secret: true);
                return;
            }
        }
        var metadata = new Dictionary<string, string>
        {
            ["site"] = Cfg.Str("autotest_site"), ["outlet"] = Cfg.Str("autotest_outlet"), ["device_name"] = Cfg.Str("device_name"),
            ["notes"] = Cfg.Str("autotest_notes"), ["technician"] = Cfg.Str("autotest_technician"),
        };
        var destination = (Cfg.Get("autotest_storage") as JsonObject)?.DeepClone().AsObject() ?? new JsonObject { ["kind"] = "local" };
        if (N.S(destination, "kind") == "usb" && !Capture.UsbPartitions().Any(p => p.Path == N.S(destination, "path") && p.Label == N.S(destination, "label")))
        {
            message = "Selected USB is missing. Choose Save reports.";
            return;
        }
        App.Push(new AutoTestResultsScreen(App, iface, adapter, profile, metadata, destination, wifiPassword: password));
    }

    void Eject()
    {
        if (App.AutotestJobs.Any(j => j.Running)) { message = "AutoTest/report write still running. Wait before ejecting."; return; }
        if (ejectJob is { Running: true }) return;
        var destination = Cfg.Get("autotest_storage") as JsonObject;
        if (destination == null || N.S(destination, "kind") != "usb") { message = "Choose a USB report destination first."; return; }
        var path = N.S(destination, "path");
        ejectMessage = "Eject failed; see system log";
        ejectJob = new N.ThreadJob(_ =>
        {
            lock (Storage.UsbIoLock)
            {
                lock (Storage.EjectedPaths) Storage.EjectedPaths.Add(path);
                var part = Capture.UsbPartitions().FirstOrDefault(p => p.Path == path);
                if (part?.Mountpoint == null) ejectMessage = "USB report writes complete; safe to remove.";
                else
                {
                    var (ok, m) = Capture.EjectDrive(part.Mountpoint);
                    ejectMessage = ok ? m : "USB busy: " + m;
                }
            }
        });
        message = "Finishing USB writes…";
    }

    public override bool Update()
    {
        if (ejectJob is { Running: false }) { message = ejectMessage; ejectJob = null; return true; }
        return false;
    }

    public override void DrawBody() => Ui.Text(message, 6, H - 60, 11, T.HEAD, maxW: W - 12);
}

public sealed class ProfileScreen : Screen
{
    readonly JsonObject profile;
    string? pendingPassword;
    string pendingPasswordSsid;
    string message;
    ListView<ProfileRow> list = null!;

    sealed record ProfileRow(string Key, string Label, string Value, bool Toggle);

    public ProfileScreen(App app, JsonObject source) : base(app)
    {
        Title = "AutoTest profile";
        pendingPassword = AutoTestUi.WifiPassword(app, source);
        pendingPasswordSsid = N.S(source, "wifi_ssid");
        profile = source.DeepClone().AsObject();
        if (!N.S(source, "id").StartsWith("custom-"))
        {
            profile["id"] = "custom-" + Guid.NewGuid().ToString("N")[..10];
            profile["name"] = N.S(source, "name") + " custom";
        }
        message = AutoTest.CheckList(source).Contains("wifi_connect") ? "Temporary Wi-Fi test; password stays in RAM, never reports." : "Built-in profiles are copied; originals stay available.";
    }

    List<string> ChecksMut() => AutoTest.CheckList(profile);
    void SetChecks(List<string> c) => profile["checks"] = new JsonArray(c.Select(x => (JsonNode?)x).ToArray());

    protected override void Build()
    {
        list = Add(new ListView<ProfileRow>(new R(6, Hdr + 6, W - 12, H - Hdr - 80), 55, Row, Select, "Profile"));
        Add(new Button(new R(6, H - 42, W - 12, 36), "Save profile", Save, "primary", fontSize: 15));
        Refresh();
    }

    void Refresh()
    {
        var fields = new List<(string, string)>
        {
            ("name", "Profile name"), ("speed", "Minimum link speed (Mb/s; 0 = any)"), ("subnet", "Expected IPv4 subnet (blank = any)"),
            ("gateway", "Expected gateway (blank = any)"), ("dns_server", "DNS server override (blank = link DNS)"), ("vlan", "Expected VLAN (blank = any)"),
            ("vlan_source", "Check VLAN using"), ("hostname", "DNS / HTTPS hostname"), ("internal_hostname", "Additional internal DNS name (optional)"),
            ("tcp_port", "TCP service port (HTTPS remains 443)"), ("discovery_seconds", "Switch discovery window (3–65 s)"), ("ping_count", "Stability ping count (2–30)"),
        };
        var wifiFields = new List<(string, string)> { ("wifi_ssid", "Wi-Fi SSID (scan / choose)"), ("wifi_security", "Wi-Fi security"), ("wifi_hidden", "Hidden Wi-Fi network"), ("wifi_password", "Wi-Fi password (RAM only)") };
        var checks = ChecksMut();
        fields = checks.Contains("wifi_connect") ? fields.Take(1).Concat(wifiFields).Concat(fields.Skip(1)).ToList() : fields.Concat(wifiFields).ToList();
        var sec = N.S(profile, "wifi_security");
        string Value(string key) => key switch
        {
            "wifi_password" => sec == "open" ? "Not required (open)" : pendingPassword != null && pendingPasswordSsid == N.S(profile, "wifi_ssid") ? "Entered for this session" : "Not entered",
            "wifi_security" => sec switch { "open" => "Open network", "wpa-psk" => "WPA2 / WPA3 Personal", "sae" => "WPA3 Personal only", _ => "Unsupported security" },
            "wifi_hidden" => profile["wifi_hidden"] is JsonValue hv && hv.TryGetValue<bool>(out var h) && h ? "Hidden" : "Visible",
            "vlan_source" => AutoTest.VlanSources.GetValueOrDefault(N.S(profile, "vlan_source", "advertised")) ?? "",
            _ => profile[key]?.ToString() ?? "",
        };
        list.SetItems(fields.Select(f => new ProfileRow(f.Item1, f.Item2, Value(f.Item1), false))
            .Concat(AutoTest.Checks.Select(k => new ProfileRow(k, AutoTest.Labels[k], checks.Contains(k) ? "Enabled" : "Disabled", true))));
    }

    void Row(R r, ProfileRow item, bool pressed)
    {
        Ui.C.Card(r, 7, pressed ? T.PANEL2 : T.PANEL);
        Ui.Text(item.Label, r.X + 8, r.Y + 5, 12, T.FG, true, maxW: r.W - 16 - (item.Toggle ? 50 : 0));
        if (item.Toggle)
        {
            bool on = item.Value == "Enabled";
            var sw = new R(r.Right - 46, r.CenterY - 9, 36, 18);
            Ui.C.Rect(on ? T.CAT : T.PANEL2, sw, 0, 9);
            Ui.C.Circle(on ? T.WHITE : T.DIM, on ? sw.Right - 9 : sw.X + 9, sw.CenterY, 7);
            Ui.Text(item.Value, r.X + 8, r.Y + 29, 11, on ? T.GOOD : T.DIM, maxW: r.W - 70);
        }
        else Ui.Text(item.Value != "" ? item.Value : "not set", r.X + 8, r.Y + 29, 11, T.HEAD, maxW: r.W - 16);
    }

    void Select(ProfileRow item)
    {
        var key = item.Key;
        switch (key)
        {
            case "wifi_ssid": ChooseWifiSsid(); return;
            case "wifi_password":
                if (N.S(profile, "wifi_security") == "open") { message = "Open network selected; no password is required."; return; }
                Keyboard("Wi-Fi password (session only)", pendingPassword ?? "", v => { pendingPassword = v; pendingPasswordSsid = N.S(profile, "wifi_ssid"); Refresh(); }, allowEmpty: true, secret: true);
                return;
            case "vlan_source":
                App.Push(new ChoiceScreen(App, item.Label, AutoTest.VlanSources.Select(kv => new Choice(kv.Value,
                    kv.Key == "advertised" ? "Uses the native/PVID VLAN the switch advertises" : "Uses 802.1Q tags seen on the wire; VLAN 1 matches untagged traffic", kv.Key)).ToList(),
                    v => { profile[key] = (string)v!; Refresh(); }));
                return;
            case "wifi_security":
                App.Push(new ChoiceScreen(App, item.Label, new() { new("Open network", "", "open"), new("WPA2 / WPA3 Personal", "", "wpa-psk"), new("WPA3 Personal only", "", "sae") },
                    v => { profile[key] = (string)v!; Refresh(); }));
                return;
            case "wifi_hidden":
                App.Push(new ChoiceScreen(App, item.Label, new() { new("Visible SSID", "", false), new("Hidden SSID", "", true) },
                    v => { profile[key] = (bool)v!; Refresh(); }));
                return;
        }
        if (item.Toggle)
        {
            var checks = ChecksMut();
            if (checks.Contains(key)) checks.Remove(key); else checks.Add(key);
            SetChecks(checks);
            Refresh();
            if (key == "wifi_connect" && checks.Contains(key)) { list.Offset = 0; message = "Choose the Wi-Fi SSID, security and session password."; }
        }
        else Keyboard(item.Label, profile[key]?.ToString() ?? "", v => { profile[key] = v.Trim(); Refresh(); }, allowEmpty: true);
    }

    void ChooseWifiSsid()
    {
        var adapters = N.ListIfaces().Where(a => a.Kind == "wifi").ToList();
        if (adapters.Count == 0) { message = "No Wi-Fi adapter found."; return; }
        var preferred = adapters.FirstOrDefault(a => a.Name == Cfg.Str("autotest_interface"));
        void Scan(string iface)
        {
            Cfg.Set("autotest_interface", iface);
            App.Push(new WifiSsidScreen(App, iface, SelectSsid));
        }
        if (preferred != null || adapters.Count == 1) Scan((preferred ?? adapters[0]).Name);
        else App.Push(new ChoiceScreen(App, "Wi-Fi adapter", adapters.Select(a => new Choice($"{a.Label} · {a.Name}", a.Product, a.Name)).ToList(), v => Scan((string)v!)));
    }

    void SelectSsid(object? value)
    {
        void Chosen(string ssid, string security, bool hidden)
        {
            int n = System.Text.Encoding.UTF8.GetByteCount(ssid);
            if (n is < 1 or > 32) { message = "SSID must contain 1–32 bytes."; return; }
            profile["wifi_ssid"] = ssid; profile["wifi_security"] = security; profile["wifi_hidden"] = hidden;
            pendingPassword = null; pendingPasswordSsid = ssid;
            var checks = ChecksMut();
            if (!checks.Contains("wifi_connect")) { checks.Insert(0, "wifi_connect"); SetChecks(checks); }
            Refresh();
            message = "Temporary Wi-Fi test switches this adapter, then restores the previous connection.";
        }
        if (value is (string ssid, string sec)) Chosen(ssid, sec, false);
        else Keyboard("Wi-Fi SSID (manual / hidden)", N.S(profile, "wifi_ssid"), s => Chosen(s, N.S(profile, "wifi_security", "wpa-psk"), true), allowEmpty: true);
    }

    void Save()
    {
        try
        {
            var p = AutoTest.ValidateProfile(profile);
            AutoTest.SaveCustom(Cfg, p);
            if (pendingPassword != null && pendingPasswordSsid == N.S(p, "wifi_ssid")) AutoTestUi.RememberWifiPassword(App, p, pendingPassword);
            else App.AutotestWifiCredentials.Remove(N.S(p, "id"));
            pendingPassword = null;
            App.Pop();
        }
        catch (FormatException e) { message = e.Message; }
    }

    public override void DrawBody() => Ui.Text(message, 6, H - 66, 11, T.WARN, maxW: W - 12);
    public override void OnExit() => pendingPassword = null;
}

public sealed class AutoTestResultsScreen : Screen
{
    readonly string testIface;
    readonly N.IfaceInfo adapter;
    readonly JsonObject profile;
    readonly Dictionary<string, string> metadata;
    JsonObject destination;
    AutoTestJob? job;
    N.ThreadJob? saveJob;
    volatile string saveMessage = "";
    int idx;
    string message = "Starting";
    readonly JsonObject? retained;
    string? wifiPassword;
    Button action = null!, nextOutlet = null!;
    LogView log = null!;
    ResultViews? rv;
    List<Card> retainedCards = new();

    public AutoTestResultsScreen(App app, string iface, N.IfaceInfo adapter, JsonObject profile, Dictionary<string, string> metadata, JsonObject destination,
        JsonObject? report = null, string? wifiPassword = null) : base(app)
    {
        Title = "AutoTest results";
        testIface = iface; this.adapter = adapter; this.profile = profile; this.metadata = metadata; this.destination = destination;
        retained = report; this.wifiPassword = wifiPassword;
    }

    public override string? HeaderIcon => "autotest";

    public static AutoTestResultsScreen FromReport(App app, JsonObject report)
    {
        var md = new[] { "site", "outlet", "notes", "technician" }.ToDictionary(k => k, k => N.S(report, k));
        var ad = report["adapter"] as JsonObject ?? new();
        var info = new N.IfaceInfo(N.S(ad, "name"), N.S(ad, "kind"), N.S(ad, "bus"), N.S(ad, "driver"), N.S(ad, "product"), N.S(ad, "label"));
        return new AutoTestResultsScreen(app, N.S(ad, "name"), info, report["profile_settings"] as JsonObject ?? new(), md,
            (app.Cfg.Get("autotest_storage") as JsonObject)?.DeepClone().AsObject() ?? new JsonObject { ["kind"] = "local" }, report);
    }

    protected override void Build()
    {
        action = Add(new Button(new R(6, Hdr + 6, W - 130, 32), "Stop AutoTest", Act, "stop", fontSize: 14) { Icon = "stop" });
        nextOutlet = Add(new Button(new R(W - 118, Hdr + 6, 112, 32), "Next outlet", NextOutlet, fontSize: 13) { Enabled = false });
        log = Add(new LogView(new R(6, Hdr + 64, W - 12, H - Hdr - 86), 11));
        rv = new ResultViews(this, "diagnostics", log, Data);
    }

    (List<Card>, string) Data()
    {
        var cards = job?.Results ?? retainedCards;
        var raw = string.Join("\n", log.Src.Select(l => l.Item1));
        return (cards, raw);
    }

    void Worker(AutoTestJob j)
    {
        try { AutoTest.Run(j, testIface, adapter, profile, metadata, wifiPassword); }
        finally { wifiPassword = null; }
        App.AutotestLastReport = j.Report;
        Persist(j, j.Report, destination);
    }

    static void Persist(N.ThreadJob j, JsonObject report, JsonObject dest, Action<string, string?>? done = null)
    {
        if (j is AutoTestJob a) a.Phase = "Saving report";
        string msg; string? path = null;
        try { path = Reports.SaveToDestination(report, dest); msg = "Saved JSON + offline reader"; }
        catch (Exception e) when (e is IOException or FormatException or UnauthorizedAccessException or InvalidOperationException) { msg = "Save failed: " + e.Message; }
        if (j is AutoTestJob at) { at.SavedPath = path; at.SaveMessage = msg; }
        done?.Invoke(msg, path);
        j.Emit(msg, path != null ? T.GOOD : T.WARN);
    }

    public override void OnEnter()
    {
        if (App.Stack.Count > 1 && App.Stack[^2] is not AutoTestScreen) nextOutlet.Label = "Back";
        if (retained != null)
        {
            var checks = retained["checks"] as JsonArray ?? new();
            foreach (var c in checks)
            {
                var status = N.S(c, "status");
                retainedCards.Add(new Card(N.S(c, "name"), c?["value"]?.ToString() ?? "None", N.S(c, "detail"), AutoTest.Colour(status),
                    Expected: c?["expected"]?.ToString(), Evidence: N.S(c, "evidence") == "" ? null : N.S(c, "evidence")));
                log.Append($"{N.S(c, "name")}: {c?["value"]}\n{N.S(c, "detail")}\n{N.S(c, "evidence")}", T.FG);
            }
            saveMessage = "Retained report · Save / copy to export";
            message = (checks.Count > 0 && N.S(retained, "status") != "cancelled" ? "Result: " + AutoTest.StatusLabel(retained) + " · " : "") + saveMessage;
            action.Label = "Save / copy report"; action.Style = "primary"; action.Icon = "file";
            nextOutlet.Enabled = true;
            App.AutotestLastReport = retained;
        }
        else
        {
            job = new AutoTestJob(Worker);
            AutoTestUi.Track(App, job);
        }
    }

    JsonObject? Report => job?.Report ?? retained;

    void Act()
    {
        if (job is { Running: true }) { job.Stop(); return; }
        if (Report == null || saveJob is { Running: true }) return;
        App.Push(new ChoiceScreen(App, "Save report again", AutoTestUi.StorageChoices(), v =>
        {
            destination = ((JsonObject)v!).DeepClone().AsObject();
            Cfg.Set("autotest_storage", destination.DeepClone());
            var report = Report!;
            var dest = destination;
            saveJob = new N.ThreadJob(j => Persist(j, report, dest, (m, _) => saveMessage = m));
            AutoTestUi.Track(App, saveJob);
            App.Dirty = true;
        }));
    }

    public override bool Update()
    {
        bool changed = false;
        if (job != null)
        {
            var fresh = job.Lines.From(idx);
            if (fresh.Count > 0) { idx += fresh.Count; log.Extend(fresh.Select(l => (l.Text, l.Colour))); changed = true; }
        }
        if (saveJob != null)
        {
            var fresh = saveJob.Lines.All();
            if (!saveJob.Running && fresh.Count > 0 && (log.Src.Count == 0 || log.Src[^1].Item1 != fresh[^1].Text)) { log.Append(fresh[^1].Text, fresh[^1].Colour); changed = true; }
        }
        N.JobBase? source = (N.JobBase?)saveJob ?? job;
        if (source != null)
        {
            nextOutlet.Enabled = !source.Running;
            string msg;
            if (source.Running) msg = source == job ? job!.Phase : "Saving report";
            else msg = source == saveJob ? (saveMessage != "" ? saveMessage : "Report unavailable") : (job!.SaveMessage != "" ? job.SaveMessage : "Report unavailable");
            var report = Report;
            if (job is { Running: false } && report != null && N.S(report, "status") != "cancelled" && report["checks"] is JsonArray { Count: > 0 })
                msg = "Result: " + AutoTest.StatusLabel(report) + " · " + msg;
            if (!source.Running && report != null)
            {
                App.AutotestLastReport = report;
                action.Label = "Save / copy report"; action.Style = "primary"; action.Icon = "file";
            }
            if (msg != message) { message = msg; changed = true; }
        }
        if (rv != null) changed = rv.Tick() || changed;
        return changed;
    }

    void NextOutlet()
    {
        if (job is { Running: true } || saveJob is { Running: true }) return;
        App.Pop();
        if (App.Stack.Count > 0 && App.Top is AutoTestScreen at)
        {
            Cfg.Set("autotest_outlet", "", save: false);
            Cfg.Set("autotest_notes", "");
            at.EditOutlet();
        }
    }

    public override void OnExit() { if (job is { Running: true }) job.Stop(); }

    public override void DrawBody()
    {
        Ui.Text(metadata.GetValueOrDefault("site", "") + " · " + testIface, 6, Hdr + 43, 11, T.HEAD, maxW: W - 12);
        var colour = message.StartsWith("Result: Pass") ? T.GOOD : message.StartsWith("Result: Fail") ? T.BAD : message.StartsWith("Result: Warning") ? T.WARN : T.HEAD;
        Ui.Text(message, 6, H - 19, 11, colour, true, maxW: W - 12);
    }
}

public sealed class ReportLibraryScreen : ChoiceScreen
{
    public ReportLibraryScreen(App app) : base(app, "Saved reports", Load(), null) { }

    static List<Choice> Load()
    {
        var library = new Dictionary<string, JsonObject>();
        var home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        foreach (var root in new[] { Reports.LocalRoot, Path.Combine(home, ".local/share/netmon/report-library") })
        {
            try { foreach (var r in Reports.LoadReports(root).Item1) library[N.S(r, "id")] = r; }
            catch (Exception e) when (e is IOException or FormatException or UnauthorizedAccessException) { }
        }
        return library.Values.OrderByDescending(r => N.S(r, "started_at"))
            .Select(r => new Choice(N.S(r, "site") + " · " + (N.S(r, "outlet") != "" ? N.S(r, "outlet") : "Unlabelled"), AutoTest.StatusLabel(r) + " · " + N.S(r, "started_at"), r)).ToList();
    }

    protected override void Select(Choice item) => App.Push(AutoTestResultsScreen.FromReport(App, (JsonObject)item.Value!));
}

public sealed class WifiSsidScreen : ChoiceScreen
{
    readonly string iface;
    N.ThreadJob? job;
    bool loaded;
    List<Bss> networks = new();
    string? error;

    public WifiSsidScreen(App app, string iface, Action<object?> onSelect)
        : base(app, "Choose Wi-Fi SSID", new() { new("Enter SSID manually / hidden", "Scanning " + iface + "…", "manual") }, onSelect)
    {
        this.iface = iface;
    }

    public override void OnEnter() => job = new N.ThreadJob(_ => { var (b, e) = WifiTool.Scan(iface); networks = b; error = e; });

    public override bool Update()
    {
        if (job == null || job.Running || loaded) return false;
        loaded = true;
        var best = new Dictionary<string, Bss>();
        foreach (var ap in networks)
            if (ap.Ssid != "" && (!best.TryGetValue(ap.Ssid, out var cur) || (ap.Signal ?? -1000) > (cur.Signal ?? -1000))) best[ap.Ssid] = ap;
        var choices = new List<Choice> { new("Enter SSID manually / hidden", error ?? iface + " · select a visible network", "manual") };
        foreach (var (ssid, ap) in best.OrderBy(k => k.Key, StringComparer.Ordinal))
        {
            var sec = ap.Security;
            var mode = sec == "Open" ? "open" : sec == "WPA3" ? "sae" : sec.EndsWith("-Ent") || sec is "WEP" or "OWE" ? "unsupported" : "wpa-psk";
            choices.Add(new(ssid, $"{ap.Signal?.ToString("0") ?? "?"} dBm · {sec}", (ssid, mode)));
        }
        SetChoices(choices);
        return true;
    }

    public override void OnExit() => job?.Stop();
}

/// <summary>AutoTest → Test profile → Import from USB: copy a creator-made profile into the library.</summary>
public sealed class ProfileImportScreen : ChoiceScreen
{
    N.ThreadJob? job;
    bool loaded;
    readonly Action<string> onDone;
    readonly List<(string Drive, string Name, JsonObject Profile)> found = new();
    readonly List<string> warnings = new();
    static readonly string[] Fs = { "vfat", "exfat", "ntfs", "ext2", "ext3", "ext4" };

    public ProfileImportScreen(App app, Action<string> onDone)
        : base(app, "Import profile from USB", new() { new("Looking for profiles…", "Reading PiNetMon/profiles on USB drives", null) }, null)
    {
        this.onDone = onDone;
    }

    public override void OnEnter() => job = new N.ThreadJob(j =>
    {
        foreach (var part in Capture.UsbPartitions())
        {
            if (((N.ThreadJob)j).Cancel) return;
            if (!Fs.Contains(part.FsType)) continue;
            try
            {
                var (f, w) = Reports.WithUsbVolume(part, root => AutoTest.UsbProfiles(root));
                lock (found) found.AddRange(f.Select(x => (Capture.DriveLabel(part), x.Name, x.Profile)));
                lock (warnings) warnings.AddRange(w.Select(x => Capture.DriveLabel(part) + " · " + x));
            }
            catch (Exception e) when (e is IOException or FormatException or UnauthorizedAccessException) { lock (warnings) warnings.Add(Capture.DriveLabel(part) + ": " + e.Message); }
        }
    });

    public override bool Update()
    {
        if (job == null || job.Running || loaded) return false;
        loaded = true;
        var existing = AutoTest.Profiles(Cfg).Select(p => N.S(p, "id")).ToHashSet();
        var choices = found.Select(f => new Choice(N.S(f.Profile, "name"), $"{f.Drive} · {AutoTest.CheckList(f.Profile).Count} checks · {(existing.Contains(N.S(f.Profile, "id")) ? "replaces the copy on this unit" : "new")}", f.Profile)).ToList();
        if (choices.Count == 0)
        {
            var lines = job.Lines.All();
            var err = lines.Count > 0 ? lines[^1].Text : "";
            choices.Add(new("No profiles found", err != "" ? err : warnings.Count > 0 ? warnings[0] : "Save profiles to PiNetMon/profiles on a USB drive (Device → Make USB ready)", null));
        }
        else if (warnings.Count > 0) choices.Add(new($"{warnings.Count} file(s) skipped", warnings[0], null));
        SetChoices(choices);
        return true;
    }

    protected override void Select(Choice item)
    {
        if (item.Value is not JsonObject profile) return;
        try
        {
            bool replaced = AutoTest.ImportProfile(Cfg, profile);
            onDone((replaced ? "Updated" : "Imported") + $" '{N.S(profile, "name")}' and selected it.");
        }
        catch (FormatException e) { onDone("Import failed: " + e.Message); }
        App.Pop();
    }

    public override void OnExit() => job?.Stop();
}
