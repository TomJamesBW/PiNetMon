using System.Diagnostics;
using System.Text;
using System.Text.Json.Nodes;
using PiNetMon.Core;
using PiNetMon.Gfx;
using PiNetMon.UI;

namespace PiNetMon.Tools;

public sealed record UsbDisk(string Path, long Size, string Model, List<UsbPart> Parts, List<string> Mounted);

/// <summary>Device → Make USB ready: erase a USB drive and lay it out for PiNetMon (usbprep.py).</summary>
public static class UsbPrep
{
    public const string LabelExfat = "PiNetMonUSB", LabelFat32 = "PINETMONUSB";
    public const string CreatorName = "AutoTest-ProfileCreator.html";
    static string Creator => Path.Combine(AppContext.BaseDirectory, "assets", CreatorName);
    public static readonly string ShareDir = "Share";
    public static readonly string[] Directories = { Reports.ReportDir, Heatmap.SurveyDir, AutoTest.ProfileDir, CapReader.CaptureSubdir, ShareDir };
    const string PrepMounts = "/run/netmon/usb-prep";
    static readonly string[] SystemMounts = { "/", "/boot", "/boot/firmware", "[SWAP]" };
    const long MbrLimit = 2L * 1024 * 1024 * 1024 * 1024;   // MBR partitions stop at 2 TiB; larger drives get GPT
    const string MsBasicData = "EBD0A0A2-B9E5-4433-87C0-68B6B72699C7";
    const string Readme = @"PiNetMon USB drive  (prepared by PiNetMon {version} on {date})

Open these in any web browser. Nothing is uploaded; no internet needed.
  reportreader.html              AutoTest reports
  heatmap.html                   Wi-Fi survey heat maps
  capturereader.html             packet captures
  AutoTest-ProfileCreator.html   make AutoTest profiles

Folders
  PiNetMon/reports/    AutoTest reports (JSON), written by the unit
  PiNetMon/surveys/    Wi-Fi surveys (JSON), written by the unit
  PiNetMon/profiles/   AutoTest profiles. Save from the Profile Creator here, then on the
                       unit: AutoTest -> Test profile -> Import from USB.
  netmon-captures/     packet captures (.pcap), written by the unit
  Share/               your own files. On the unit, Device -> Host SMB shares this
                       folder over the network (Windows \\<unit IP>\Share,
                       macOS smb://<unit IP>/Share) until it is turned off or the
                       unit restarts.

The unit refreshes the readers each time this drive is plugged in.
";

    static (int Rc, string Out) Run(string[] cmd, double timeout = 60, string? input = null)
    {
        if (N.Which(cmd[0]) == null) return (127, $"{cmd[0]}: not installed");
        var r = N.Sh(cmd, timeout, input);
        return r.Rc == -1 ? (124, $"{cmd[0]}: timed out") : r;
    }

    static List<string> Mounts(JsonNode? node)
    {
        var found = new List<string>();
        if (node == null) return found;
        if (node["mountpoint"] is JsonValue mp) found.Add(mp.ToString());
        if (node["mountpoints"] is JsonArray mps) found.AddRange(mps.Where(x => x != null).Select(x => x!.ToString()));
        if (node["children"] is JsonArray ch) foreach (var c in ch) found.AddRange(Mounts(c));
        return found.Where(m => m != "").ToList();
    }

    /// <summary>Whole USB disks that are safe to erase.</summary>
    public static List<UsbDisk> UsbDisks(JsonNode? lsblk = null)
    {
        if (lsblk == null)
        {
            var (_, o) = N.Sh(new[] { "lsblk", "-J", "-b", "-o", "NAME,PATH,TRAN,RM,TYPE,SIZE,FSTYPE,LABEL,MOUNTPOINT,VENDOR,MODEL" }, 5);
            try { lsblk = JsonNode.Parse(o); } catch { return new(); }
        }
        var disks = new List<UsbDisk>();
        foreach (var disk in lsblk?["blockdevices"] as JsonArray ?? new())
        {
            if (disk == null) continue;
            var name = N.S(disk, "name");
            if (N.S(disk, "type") != "disk" || new[] { "mmcblk", "zram", "loop", "nvme" }.Any(name.StartsWith)) continue;
            var rm = disk["rm"]?.ToString();
            if (!(N.S(disk, "tran") == "usb" || rm is "true" or "True" or "1")) continue;
            var mounts = Mounts(disk);
            if (mounts.Any(m => SystemMounts.Contains(m))) continue;   // the drive this Pi is running from
            long size = long.TryParse(disk["size"]?.ToString(), out var s) ? s : 0;
            if (size <= 0) continue;   // card reader with no card
            var parts = (disk["children"] as JsonArray ?? new()).Where(c => c != null).Select(c =>
                new UsbPart(N.S(c, "path") is { Length: > 0 } p ? p : "/dev/" + N.S(c, "name"), N.S(c, "label"), N.S(c, "fstype"),
                    long.TryParse(c!["size"]?.ToString(), out var cs) ? cs : 0, c["mountpoint"] is JsonValue m && m.ToString() != "" ? m.ToString() : null)).ToList();
            var model = string.Join(" ", new[] { N.S(disk, "vendor"), N.S(disk, "model") }.Select(x => x.Trim()).Where(x => x != ""));
            disks.Add(new UsbDisk(N.S(disk, "path") is { Length: > 0 } dp ? dp : "/dev/" + name, size, model != "" ? model : "USB drive", parts, mounts));
        }
        return disks;
    }

    public static string PartitionPath(string disk) => disk + (char.IsDigit(disk[^1]) ? "p1" : "1");

    /// <summary>("exfat", label) when mkfs.exfat exists, else ("vfat", label), else null.</summary>
    public static (string Fs, string Label)? Filesystem() =>
        N.Have("mkfs.exfat") ? ("exfat", LabelExfat) : N.Have("mkfs.vfat") ? ("vfat", LabelFat32) : null;

    public static string SfdiskScript(long size, string fstype) =>
        size > MbrLimit ? $"label: gpt\n,,{MsBasicData}\n" : $"label: dos\n,,{(fstype == "exfat" ? "7" : "c")}\n";

    public static string[] MkfsCommand(string fstype, string label, string part) =>
        fstype == "exfat" ? new[] { "mkfs.exfat", "-L", label, part } : new[] { "mkfs.vfat", "-F", "32", "-n", label, part };

    /// <summary>Write the readers, the profile creator, README.txt and the folder layout.</summary>
    public static List<string> Populate(string root)
    {
        foreach (var d in Directories) Directory.CreateDirectory(Reports.Inside(root, d));
        var written = new List<string> { Reports.RefreshReader(root), Heatmap.RefreshViewer(root), CapReader.RefreshReader(root) };
        var target = Reports.Inside(root, CreatorName);
        Reports.Atomic(target, File.ReadAllBytes(Creator));
        written.Add(target);
        var readme = Readme.Replace("{version}", App.Version).Replace("{date}", DateTime.Now.ToString("yyyy-MM-dd"));
        target = Reports.Inside(root, "README.txt");
        Reports.Atomic(target, Encoding.UTF8.GetBytes(readme.Replace("\r\n", "\n").Replace("\n", "\r\n")));   // CRLF: opens cleanly in Notepad
        written.Add(target);
        return written;
    }

    static string Step(N.ThreadJob job, string label, string[] cmd, double timeout = 60, string? input = null)
    {
        job.Emit("• " + label);
        var (rc, o) = Run(cmd, timeout, input);
        if (rc != 0) throw new IOException($"{label} failed: {(o.Trim() != "" ? o.Trim().Split('\n')[^1] : $"exit {rc}")}");
        return o;
    }

    static bool WaitFor(string path, double seconds = 15)
    {
        var sw = Stopwatch.StartNew();
        while (sw.Elapsed.TotalSeconds < seconds)
        {
            if (File.Exists(path)) return true;
            Run(new[] { "udevadm", "settle", "--timeout=2" }, 5);
            Thread.Sleep(300);
        }
        return File.Exists(path);
    }

    static bool IsMount(string path) => File.ReadAllLines("/proc/mounts").Any(l => l.Split(' ').ElementAtOrDefault(1) == path);

    /// <summary>ThreadJob worker. Erases disk.Path; returns true when the drive is ready.</summary>
    public static bool Prepare(N.ThreadJob job, UsbDisk disk)
    {
        var fs = Filesystem() ?? throw new IOException("No exFAT or FAT32 tools: sudo apt install exfatprogs dosfstools");
        var (fstype, label) = fs;
        string part;
        lock (Storage.UsbIoLock)
        {
            var current = UsbDisks().FirstOrDefault(d => d.Path == disk.Path);
            if (current == null || current.Size != disk.Size || current.Model != disk.Model) throw new IOException("That drive changed or was removed. Choose it again.");
            if (SmbShare.Active() && current.Parts.Any(p => p.Mountpoint == SmbShare.Mount)) throw new IOException("This drive is shared by Host SMB. Turn sharing off first.");
            foreach (var p in current.Parts) if (p.Mountpoint != null) Step(job, "Unmount " + p.Mountpoint, new[] { "umount", p.Mountpoint }, 30);
            if (job.Cancel) throw new IOException("Cancelled before erasing; the drive is unchanged.");
            foreach (var p in current.Parts) Run(new[] { "wipefs", "-a", p.Path }, 30);
            Step(job, "Erase old partitions", new[] { "wipefs", "-a", disk.Path }, 30);
            Step(job, "Create partition table", new[] { "sfdisk", "--wipe", "always", "--wipe-partitions", "always", disk.Path }, 60, SfdiskScript(disk.Size, fstype));
            Run(new[] { "blockdev", "--rereadpt", disk.Path }, 15);
            part = PartitionPath(disk.Path);
            if (!WaitFor(part)) throw new IOException("The new partition did not appear. Unplug the drive and try again.");
            Step(job, $"Format {(fstype == "exfat" ? "exFAT" : "FAT32")} · label {label}", MkfsCommand(fstype, label, part), 600);
            Run(new[] { "udevadm", "settle", "--timeout=5" }, 10);
            var mount = Path.Combine(PrepMounts, Path.GetFileName(part));
            Directory.CreateDirectory(mount);
            if (IsMount(mount)) Run(new[] { "umount", mount }, 20);
            var auto = UsbDisks().Where(d => d.Path == disk.Path).SelectMany(d => d.Parts).FirstOrDefault(p => p.Path == part && p.Mountpoint != null)?.Mountpoint;
            string root;
            if (auto != null) root = auto;
            else { Step(job, "Mount", new[] { "mount", "-o", "nodev,nosuid,noexec", part, mount }, 30); root = mount; }
            try
            {
                job.Emit("• Copy readers, Profile Creator and folders");
                foreach (var path in Populate(root)) job.Emit("    " + Path.GetRelativePath(root, path), T.DIM);
                foreach (var d in Directories) job.Emit("    " + d + "/", T.DIM);
            }
            finally
            {
                Run(new[] { "sync" }, 120);
                var (rc, _) = Run(new[] { "umount", root }, 30);
                if (rc != 0) job.Emit("Could not unmount: wait, then use Eject before removing.", T.WARN);
            }
            lock (Storage.EjectedPaths) Storage.EjectedPaths.Add(part);
        }
        job.Emit($"✓ {label} is ready. Safe to remove.", T.GOOD);
        return true;
    }
}
