import os
import sys

def peak_mb():
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        class Memory(ctypes.Structure):
            _fields_ = [("cb",wintypes.DWORD),("faults",wintypes.DWORD)] + [(n,ctypes.c_size_t) for n in ("peak","ws","pp","p","np","n","page","peakpage")]
        m = Memory(); m.cb = ctypes.sizeof(m)
        get_process=ctypes.windll.kernel32.GetCurrentProcess
        get_process.restype=wintypes.HANDLE
        read=ctypes.windll.psapi.GetProcessMemoryInfo
        read.argtypes=[wintypes.HANDLE,ctypes.POINTER(Memory),wintypes.DWORD]
        if not read(get_process(),ctypes.byref(m),m.cb):
            raise OSError("Medida de memória indisponível")
        return m.peak/1048576
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1048576 if sys.platform=="darwin" else 1024)

