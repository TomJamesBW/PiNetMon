using System.Runtime.InteropServices;

namespace PiNetMon.Native;

/// <summary>AF_PACKET raw socket (layer 2) with VLAN tags from PACKET_AUXDATA, via libc.</summary>
public sealed unsafe class RawPacket : IDisposable
{
    const int AF_PACKET = 17, SOCK_RAW = 3, SOL_PACKET = 263, SOL_SOCKET = 1;
    const int PACKET_ADD_MEMBERSHIP = 1, PACKET_DROP_MEMBERSHIP = 2, PACKET_MR_PROMISC = 1, PACKET_AUXDATA = 8;
    const int SO_RCVTIMEO = 20;
    public const int PACKET_OUTGOING = 4;
    const uint TP_STATUS_VLAN_VALID = 1 << 4;

    [StructLayout(LayoutKind.Sequential)] struct SockaddrLl { public ushort Family, Protocol; public int Ifindex; public ushort Hatype; public byte Pkttype, Halen; public fixed byte Addr[8]; }
    [StructLayout(LayoutKind.Sequential)] struct Iovec { public void* Base; public nuint Len; }
    [StructLayout(LayoutKind.Sequential)] struct Msghdr { public void* Name; public uint NameLen; public Iovec* Iov; public nuint IovLen; public void* Control; public nuint ControlLen; public int Flags; }
    [StructLayout(LayoutKind.Sequential)] struct PacketMreq { public int Ifindex; public ushort Type, Alen; public fixed byte Address[8]; }
    [StructLayout(LayoutKind.Sequential)] struct Timeval { public nint Sec, Usec; }

    [DllImport("libc", SetLastError = true)] static extern int socket(int domain, int type, int protocol);
    [DllImport("libc", SetLastError = true)] static extern int bind(int fd, void* addr, int len);
    [DllImport("libc", SetLastError = true)] static extern int setsockopt(int fd, int level, int name, void* val, int len);
    [DllImport("libc", SetLastError = true)] static extern nint recvmsg(int fd, Msghdr* msg, int flags);
    [DllImport("libc", SetLastError = true)] static extern nint sendto(int fd, void* buf, nint len, int flags, void* addr, int alen);
    [DllImport("libc", SetLastError = true)] static extern int close(int fd);
    [DllImport("libc", SetLastError = true)] static extern uint if_nametoindex([MarshalAs(UnmanagedType.LPUTF8Str)] string name);

    readonly int fd;
    readonly int ifindex;
    bool promisc;
    readonly byte[] control = new byte[128];

    static ushort Htons(int v) => (ushort)(((v & 0xff) << 8) | ((v >> 8) & 0xff));

    public RawPacket(string iface, int protocol = 0x0003, bool promiscuous = true, double timeoutS = 0.5)
    {
        fd = socket(AF_PACKET, SOCK_RAW, Htons(protocol));
        if (fd < 0)
        {
            int e = Marshal.GetLastPInvokeError();
            throw e == 1 || e == 13 ? new UnauthorizedAccessException("capture needs root (runs as root under the service)") : new IOException($"capture unavailable: errno {e}");
        }
        ifindex = (int)if_nametoindex(iface);
        if (ifindex == 0) { close(fd); throw new IOException($"no such interface {iface}"); }
        var sa = new SockaddrLl { Family = AF_PACKET, Protocol = Htons(protocol), Ifindex = ifindex };
        if (bind(fd, &sa, sizeof(SockaddrLl)) < 0) { close(fd); throw new IOException($"bind failed: errno {Marshal.GetLastPInvokeError()}"); }
        if (promiscuous)
        {
            var mr = new PacketMreq { Ifindex = ifindex, Type = PACKET_MR_PROMISC };
            promisc = setsockopt(fd, SOL_PACKET, PACKET_ADD_MEMBERSHIP, &mr, sizeof(PacketMreq)) == 0;
        }
        int one = 1;
        setsockopt(fd, SOL_PACKET, PACKET_AUXDATA, &one, 4);
        var tv = new Timeval { Sec = (nint)Math.Floor(timeoutS), Usec = (nint)((timeoutS - Math.Floor(timeoutS)) * 1e6) };
        setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(Timeval));
    }

    /// <summary>Receive one frame. Returns length (0 on timeout, -1 on error); vlan from auxdata; outgoing flag.</summary>
    public int Receive(byte[] buffer, out int? vlan, out bool outgoing)
    {
        vlan = null; outgoing = false;
        SockaddrLl from;
        fixed (byte* b = buffer) fixed (byte* ctl = control)
        {
            var iov = new Iovec { Base = b, Len = (nuint)buffer.Length };
            var msg = new Msghdr { Name = &from, NameLen = (uint)sizeof(SockaddrLl), Iov = &iov, IovLen = 1, Control = ctl, ControlLen = (nuint)control.Length };
            nint n = recvmsg(fd, &msg, 0);
            if (n < 0)
            {
                int e = Marshal.GetLastPInvokeError();
                return e is 11 or 4 ? 0 : -1;   // EAGAIN (timeout) / EINTR
            }
            outgoing = from.Pkttype == PACKET_OUTGOING;
            // Walk control messages for PACKET_AUXDATA.
            int hdr = IntPtr.Size == 8 ? 16 : 12;
            int off = 0, clen = (int)msg.ControlLen;
            while (off + hdr <= clen)
            {
                long len = IntPtr.Size == 8 ? *(long*)(ctl + off) : *(int*)(ctl + off);
                int level = *(int*)(ctl + off + IntPtr.Size), type = *(int*)(ctl + off + IntPtr.Size + 4);
                if (len < hdr) break;
                if (level == SOL_PACKET && type == PACKET_AUXDATA && len >= hdr + 20)
                {
                    byte* d = ctl + off + hdr;
                    uint status = *(uint*)d;
                    ushort tci = *(ushort*)(d + 16);
                    if ((status & TP_STATUS_VLAN_VALID) != 0) vlan = tci & 0xFFF;
                }
                off += (int)((len + IntPtr.Size - 1) & ~(IntPtr.Size - 1));
            }
            return (int)n;
        }
    }

    /// <summary>Send a complete Ethernet frame out of the bound interface.</summary>
    public bool Send(byte[] frame)
    {
        var sa = new SockaddrLl { Family = AF_PACKET, Ifindex = ifindex, Halen = 6 };
        for (int i = 0; i < 6; i++) sa.Addr[i] = frame[i];
        fixed (byte* f = frame) return sendto(fd, f, frame.Length, 0, &sa, sizeof(SockaddrLl)) == frame.Length;
    }

    public void Dispose()
    {
        if (promisc)
        {
            var mr = new PacketMreq { Ifindex = ifindex, Type = PACKET_MR_PROMISC };
            setsockopt(fd, SOL_PACKET, PACKET_DROP_MEMBERSHIP, &mr, sizeof(PacketMreq));
        }
        close(fd);
    }
}
