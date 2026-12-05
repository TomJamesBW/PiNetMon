using System.Runtime.InteropServices;

namespace PiNetMon.Native;

internal static unsafe class Libc
{
    const string Lib = "libc";
    public const int O_RDONLY = 0, O_RDWR = 2, O_NONBLOCK = 0x800;
    public const int PROT_READ = 1, PROT_WRITE = 2, MAP_SHARED = 1;

    [DllImport(Lib, SetLastError = true)] public static extern int open([MarshalAs(UnmanagedType.LPUTF8Str)] string path, int flags);
    [DllImport(Lib, SetLastError = true)] public static extern int close(int fd);
    [DllImport(Lib, SetLastError = true)] public static extern nint read(int fd, void* buf, nint count);
    [DllImport(Lib, SetLastError = true)] public static extern nint write(int fd, void* buf, nint count);
    [DllImport(Lib, SetLastError = true)] public static extern int ioctl(int fd, nuint request, void* arg);
    [DllImport(Lib, SetLastError = true)] public static extern int ioctl(int fd, nuint request, nint arg);
    [DllImport(Lib, SetLastError = true)] public static extern void* mmap(void* addr, nint length, int prot, int flags, int fd, nint offset);
    [DllImport(Lib, SetLastError = true)] public static extern int munmap(void* addr, nint length);
    [DllImport(Lib)] public static extern uint getuid();
}
