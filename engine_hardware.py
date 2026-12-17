import ctypes
import uuid
from ctypes import wintypes


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", wintypes.BYTE * 8),
    ]

    def __init__(self, uuid_str):
        super().__init__()
        u = uuid.UUID(uuid_str)
        self.Data1, self.Data2, self.Data3, d4_0, d4_1, node = u.fields
        self.Data4[0] = d4_0
        self.Data4[1] = d4_1
        for i in range(6):
            self.Data4[2 + i] = (node >> (40 - 8 * i)) & 0xFF


IID_IDXGIFactory1 = GUID("{770aae78-f26f-4dba-a829-253c83d1b387}")
IID_IDXGIOutput6 = GUID("{068346e8-aaec-4b84-add7-137f513f77a1}")


class DXGI_ADAPTER_DESC1(ctypes.Structure):
    _fields_ = [
        ("Description", wintypes.WCHAR * 128),
        ("VendorId", wintypes.UINT),
        ("DeviceId", wintypes.UINT),
        ("SubSysId", wintypes.UINT),
        ("Revision", wintypes.UINT),
        ("DedicatedVideoMemory", ctypes.c_size_t),
        ("DedicatedSystemMemory", ctypes.c_size_t),
        ("SharedSystemMemory", ctypes.c_size_t),
        ("AdapterLuid", ctypes.c_int64),
        ("Flags", wintypes.UINT),
    ]


class DXGI_OUTPUT_DESC1(ctypes.Structure):
    _fields_ = [
        ("DeviceName", wintypes.WCHAR * 32),
        ("DesktopCoordinates", wintypes.RECT),
        ("AttachedToDesktop", wintypes.BOOL),
        ("Rotation", wintypes.UINT),
        ("Monitor", wintypes.HMONITOR),
        ("BitsPerColor", wintypes.UINT),
        ("ColorSpace", wintypes.UINT),
        ("RedPrimary", ctypes.c_float * 2),
        ("GreenPrimary", ctypes.c_float * 2),
        ("BluePrimary", ctypes.c_float * 2),
        ("WhitePoint", ctypes.c_float * 2),
        ("MinLuminance", ctypes.c_float),
        ("MaxLuminance", ctypes.c_float),
        ("MaxFullFrameLuminance", ctypes.c_float),
    ]


def _get_com_method(com_ptr, index, res_type, *arg_types):
    vtable = ctypes.cast(com_ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    func_type = ctypes.WINFUNCTYPE(res_type, ctypes.c_void_p, *arg_types)
    return func_type(vtable[index])


def enumerate_gpus_and_hdr():
    """Returns (list_of_gpu_names, detected_windows_hdr_max_nits)."""
    gpus = []
    detected_nits = 1050

    try:
        dxgi = ctypes.windll.dxgi
        factory = ctypes.c_void_p()
        hr = dxgi.CreateDXGIFactory1(ctypes.byref(IID_IDXGIFactory1), ctypes.byref(factory))
        if hr != 0 or not factory:
            return gpus, detected_nits

        enum_adapters1 = _get_com_method(
            factory, 12, ctypes.HRESULT, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p)
        )
        release_factory = _get_com_method(factory, 2, wintypes.ULONG)

        idx = 0
        while True:
            adapter = ctypes.c_void_p()
            if enum_adapters1(factory, idx, ctypes.byref(adapter)) != 0:
                break

            get_desc1 = _get_com_method(adapter, 10, ctypes.HRESULT, ctypes.POINTER(DXGI_ADAPTER_DESC1))
            desc = DXGI_ADAPTER_DESC1()
            if get_desc1(adapter, ctypes.byref(desc)) == 0:
                if not (desc.Flags & 2):
                    name = desc.Description.strip()
                    if name and name not in gpus:
                        gpus.append(name)

            enum_outputs = _get_com_method(
                adapter, 7, ctypes.HRESULT, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p)
            )
            out_idx = 0
            while True:
                output = ctypes.c_void_p()
                if enum_outputs(adapter, out_idx, ctypes.byref(output)) != 0:
                    break

                query_interface = _get_com_method(
                    output, 0, ctypes.HRESULT, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)
                )
                output6 = ctypes.c_void_p()
                if query_interface(output, ctypes.byref(IID_IDXGIOutput6), ctypes.byref(output6)) == 0 and output6:
                    get_out_desc1 = _get_com_method(
                        output6, 18, ctypes.HRESULT, ctypes.POINTER(DXGI_OUTPUT_DESC1)
                    )
                    out_desc = DXGI_OUTPUT_DESC1()
                    if get_out_desc1(output6, ctypes.byref(out_desc)) == 0:
                        if out_desc.AttachedToDesktop and out_desc.MaxLuminance > 100:
                            detected_nits = int(round(out_desc.MaxLuminance))
                    _get_com_method(output6, 2, wintypes.ULONG)(output6)

                _get_com_method(output, 2, wintypes.ULONG)(output)
                out_idx += 1

            _get_com_method(adapter, 2, wintypes.ULONG)(adapter)
            idx += 1

        release_factory(factory)
    except Exception:
        pass

    return gpus, detected_nits