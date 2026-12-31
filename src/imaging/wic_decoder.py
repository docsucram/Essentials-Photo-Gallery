"""
Zero-dependency, strictly Qt-free Windows Imaging Component (WIC) decoder
for JPEG XR / HD Photo (`.jxr`, `.wdp`, `.hdp`) via pure `ctypes` COM.

Supports:
  - Standard 8-bit SDR `.wdp` / `.hdp` / `.jxr` -> `PIL.Image.Image` (`RGB` / `RGBA`)
  - HDR / float / 16-bit scRGB `.jxr` (Windows 11 Xbox Game Bar / NVIDIA captures)
    with highlight-safe Reinhard tone mapping and sRGB gamma encoding
  - Optional `max_dim` fast-path scaling via `IWICBitmapScaler` for thumbnails
  - Header-only `get_jxr_dimensions()` without decoding pixel buffers
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

JXR_EXTENSIONS: frozenset[str] = frozenset({".jxr", ".wdp", ".hdp"})

# COM / WIC constants
_COINIT_MULTITHREADED = 0x0
_CLSCTX_INPROC_SERVER = 0x1
_RPC_E_CHANGED_MODE = -2147417850  # 0x80010106
_GENERIC_READ = 0x80000000
_WICDecodeMetadataCacheOnDemand = 0x0
_WICBitmapDitherTypeNone = 0x0
_WICBitmapPaletteTypeCustom = 0x0
_WICBitmapInterpolationModeFant = 0x3

# WICPixelFormatNumericRepresentation
_WICPixelFormatNumericRepresentationFloat = 4

# Known HDR / wide-bit-depth / scRGB WIC pixel format GUIDs (uppercase braced)
_HDR_WIDE_FMT_GUIDS: frozenset[str] = frozenset(
    {
        "{6FDDC324-4E03-4BFE-B185-3D77768DC929}",  # 128bppRGBAFloat
        "{6FDDC324-4E03-4BFE-B185-3D77768DC92A}",  # 128bppPRGBAFloat
        "{6FDDC324-4E03-4BFE-B185-3D77768DC92B}",  # 128bppRGBFloat
        "{6FDDC324-4E03-4BFE-B185-3D77768DC93A}",  # 64bppRGBAHalf
        "{6FDDC324-4E03-4BFE-B185-3D77768DC93B}",  # 64bppPRGBAHalf
        "{6FDDC324-4E03-4BFE-B185-3D77768DC942}",  # 64bppRGBHalf
        "{6FDDC324-4E03-4BFE-B185-3D77768DC91B}",  # 64bppRGBA
        "{6FDDC324-4E03-4BFE-B185-3D77768DC91C}",  # 64bppPRGBA
        "{1562FF7C-D352-46F9-979E-42976B792246}",  # 64bppBGRA
        "{8C518E8E-A4EC-468B-AE70-C9A35A9C5530}",  # 64bppPBGRA
        "{6FDDC324-4E03-4BFE-B185-3D77768DC915}",  # 48bppRGB
        "{E605A384-B468-46CE-BB2E-36F180E64313}",  # 48bppBGR
        "{6FDDC324-4E03-4BFE-B185-3D77768DC93D}",  # 32bppRGBE
        "{25238D72-FCF9-4522-B514-5578E5AD55E0}",  # 32bppRGBA1010102
        "{00DE6B9A-C101-434B-B502-D0165EE1122C}",  # 32bppRGBA1010102XR
    }
)

# Known 8-bit SDR alpha pixel format GUIDs (uppercase braced)
_SDR_ALPHA_FMT_GUIDS: frozenset[str] = frozenset(
    {
        "{6FDDC324-4E03-4B15-BE80-C75B0D095020}",  # 32bppBGRA
        "{6FDDC324-4E03-4B15-BE80-C75B0D095021}",  # 32bppPBGRA
        "{F5C7AD2D-6A8D-43DD-A7A8-A29935261A20}",  # 32bppRGBA
        "{3CC4A650-A527-4D37-A916-3142C7EBEDBA}",  # 32bppPRGBA
    }
)


def _tone_map_hdr_float_to_srgb_u8(rgba_or_rgb_f32: np.ndarray) -> np.ndarray:
    """Apply highlight-safe Reinhard tone mapping and sRGB gamma encoding to linear HDR RGB."""
    rgb = np.nan_to_num(rgba_or_rgb_f32[:, :, :3].astype(np.float32), nan=0.0, posinf=65504.0, neginf=0.0)
    rgb = np.maximum(rgb, 0.0)
    rgb = rgb / (1.0 + rgb)
    srgb = np.where(
        rgb <= 0.0031308,
        rgb * 12.92,
        1.055 * np.power(np.maximum(rgb, 0.0031308), 1.0 / 2.4) - 0.055,
    )
    return np.ascontiguousarray(np.clip(srgb * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8))


def _is_hdr_or_wide_pixel_format(
    ctypes_mod: Any,
    ole32: Any,
    factory: Any,
    f_vtable: Any,
    fmt_guid: Any,
    fmt_str: str,
    com_objs: list[Any],
) -> bool:
    """Return True if the WIC pixel format is floating-point or wide bit-depth (> 32 bpp)."""
    if fmt_str in _HDR_WIDE_FMT_GUIDS:
        return True
    try:
        from ctypes import POINTER, WINFUNCTYPE, byref, c_int32, c_uint32, c_void_p

        # IWICImagingFactory::CreateComponentInfo (slot 6)
        create_ci = WINFUNCTYPE(c_int32, c_void_p, c_void_p, POINTER(c_void_p))(f_vtable[6])
        comp_info = c_void_p()
        if create_ci(factory, byref(fmt_guid), byref(comp_info)) != 0 or not comp_info.value:
            return False
        com_objs.append(comp_info)

        # QueryInterface for IID_IWICPixelFormatInfo ({E8EDA601-3D48-431A-AB44-69059BE88BBE})
        from ctypes import Structure, c_ubyte, wintypes

        class _GUID(Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", c_ubyte * 8),
            ]

        iid_pfi = _GUID()
        ole32.CLSIDFromString("{E8EDA601-3D48-431A-AB44-69059BE88BBE}", byref(iid_pfi))
        ci_vt = ctypes_mod.cast(comp_info, POINTER(POINTER(c_void_p))).contents
        qi_fn = WINFUNCTYPE(c_int32, c_void_p, c_void_p, POINTER(c_void_p))(ci_vt[0])
        pfi = c_void_p()
        if qi_fn(comp_info, byref(iid_pfi), byref(pfi)) != 0 or not pfi.value:
            return False
        com_objs.append(pfi)

        pfi_vt = ctypes_mod.cast(pfi, POINTER(POINTER(c_void_p))).contents
        # IWICPixelFormatInfo: 0..2 IUnknown, 3..10 IWICComponentInfo, 11 GetFormatGUID, 12 GetColorContext, 13 GetBitsPerPixel, 14 GetChannelCount, 15 GetChannelMask, 16 GetNumericRepresentation (IWICPixelFormatInfo2)
        bpp = c_uint32()
        get_bpp = WINFUNCTYPE(c_int32, c_void_p, POINTER(c_uint32))(pfi_vt[13])
        if get_bpp(pfi, byref(bpp)) == 0 and bpp.value > 32:
            return True

        # Check IWICPixelFormatInfo2 ({A9DB33A2-AF5F-43C7-B679-74F5984B5AA4}) for float formats (e.g. 32bppR11G11B10Float)
        iid_pfi2 = _GUID()
        ole32.CLSIDFromString("{A9DB33A2-AF5F-43C7-B679-74F5984B5AA4}", byref(iid_pfi2))
        pfi2 = c_void_p()
        if qi_fn(comp_info, byref(iid_pfi2), byref(pfi2)) == 0 and pfi2.value:
            com_objs.append(pfi2)
            pfi2_vt = ctypes_mod.cast(pfi2, POINTER(POINTER(c_void_p))).contents
            num_rep = c_uint32()
            get_num_rep = WINFUNCTYPE(c_int32, c_void_p, POINTER(c_uint32))(pfi2_vt[17])
            if get_num_rep(pfi2, byref(num_rep)) == 0 and num_rep.value == _WICPixelFormatNumericRepresentationFloat:
                return True
    except Exception:
        pass
    return False


def get_jxr_dimensions(file_path: Path | str) -> tuple[int, int] | None:
    """Return `(width, height)` of a `.jxr`/`.wdp`/`.hdp` image via WIC header without pixel decode."""
    if sys.platform != "win32":
        return None
    try:
        p = Path(file_path)
        if not p.is_file() or p.stat().st_size <= 0:
            return None
    except OSError:
        return None

    import ctypes
    from ctypes import POINTER, Structure, WINFUNCTYPE, byref, c_int32, c_ubyte, c_uint32, c_void_p, c_wchar_p, wintypes

    ole32 = None
    coinit_ok = False
    com_objs: list[c_void_p] = []
    try:
        ole32 = ctypes.windll.ole32
        hr = ole32.CoInitializeEx(None, _COINIT_MULTITHREADED)
        coinit_ok = hr in (0, 1)

        class GUID(Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", c_ubyte * 8),
            ]

        def _guid(s: str) -> GUID:
            g = GUID()
            ole32.CLSIDFromString(s, byref(g))
            return g

        clsid_factory = _guid("{CACAF262-9370-4615-A13B-9F5539DA4C0A}")
        iid_factory = _guid("{EC5EC8A9-C395-4314-9C77-54D7A935FF70}")

        factory = c_void_p()
        hr_f = ole32.CoCreateInstance(
            byref(clsid_factory), None, _CLSCTX_INPROC_SERVER, byref(iid_factory), byref(factory)
        )
        if hr_f != 0 or not factory.value:
            return None
        com_objs.append(factory)

        f_vt = ctypes.cast(factory, POINTER(POINTER(c_void_p))).contents
        create_dec = WINFUNCTYPE(
            c_int32, c_void_p, c_wchar_p, c_void_p, wintypes.DWORD, c_uint32, POINTER(c_void_p)
        )(f_vt[3])

        decoder = c_void_p()
        if create_dec(factory, str(p), None, _GENERIC_READ, _WICDecodeMetadataCacheOnDemand, byref(decoder)) != 0 or not decoder.value:
            return None
        com_objs.append(decoder)

        d_vt = ctypes.cast(decoder, POINTER(POINTER(c_void_p))).contents
        frame = c_void_p()
        if WINFUNCTYPE(c_int32, c_void_p, c_uint32, POINTER(c_void_p))(d_vt[13])(decoder, 0, byref(frame)) != 0 or not frame.value:
            return None
        com_objs.append(frame)

        fr_vt = ctypes.cast(frame, POINTER(POINTER(c_void_p))).contents
        w = c_uint32()
        h = c_uint32()
        if WINFUNCTYPE(c_int32, c_void_p, POINTER(c_uint32), POINTER(c_uint32))(fr_vt[3])(frame, byref(w), byref(h)) == 0:
            if w.value > 0 and h.value > 0:
                return int(w.value), int(h.value)
    except Exception:
        pass
    finally:
        for obj in reversed(com_objs):
            try:
                vt = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
                WINFUNCTYPE(c_uint32, c_void_p)(vt[2])(obj)
            except Exception:
                pass
        if coinit_ok and ole32 is not None:
            try:
                ole32.CoUninitialize()
            except Exception:
                pass
    return None


def decode_jxr_via_wic(
    file_path: Path | str,
    *,
    max_dim: int | None = None,
) -> Image.Image | None:
    """
    Decode a JPEG XR / HD Photo (`.jxr`, `.wdp`, `.hdp`) image on Windows via native
    COM `IWICImagingFactory`, with optional `max_dim` scaling and automatic Reinhard
    tone mapping + sRGB gamma for HDR / float / wide bit-depth captures.

    Returns a `PIL.Image.Image` (`RGB` or `RGBA`), or `None` on non-Windows or failure.
    """
    if sys.platform != "win32":
        return None
    try:
        p = Path(file_path)
        if not p.is_file() or p.stat().st_size <= 0:
            return None
    except OSError:
        return None

    import ctypes
    from ctypes import (
        POINTER,
        Structure,
        WINFUNCTYPE,
        byref,
        c_double,
        c_float,
        c_int32,
        c_ubyte,
        c_uint32,
        c_void_p,
        c_wchar,
        c_wchar_p,
        wintypes,
    )

    ole32 = None
    coinit_ok = False
    com_objs: list[c_void_p] = []
    try:
        ole32 = ctypes.windll.ole32
        ole32.CoInitializeEx.argtypes = [c_void_p, c_uint32]
        ole32.CoInitializeEx.restype = c_int32
        ole32.CLSIDFromString.argtypes = [c_wchar_p, c_void_p]
        ole32.CLSIDFromString.restype = c_int32
        ole32.CoCreateInstance.argtypes = [c_void_p, c_void_p, c_uint32, c_void_p, POINTER(c_void_p)]
        ole32.CoCreateInstance.restype = c_int32
        hr = ole32.CoInitializeEx(None, _COINIT_MULTITHREADED)
        coinit_ok = hr in (0, 1)  # S_OK or S_FALSE; RPC_E_CHANGED_MODE leaves COM initialized
        if not coinit_ok and hr != _RPC_E_CHANGED_MODE:
            return None

        class GUID(Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", c_ubyte * 8),
            ]

        def _guid(s: str) -> GUID:
            g = GUID()
            ole32.CLSIDFromString(s, byref(g))
            return g

        clsid_factory = _guid("{CACAF262-9370-4615-A13B-9F5539DA4C0A}")
        iid_factory = _guid("{EC5EC8A9-C395-4314-9C77-54D7A935FF70}")
        guid_24bpp_rgb = _guid("{6FDDC324-4E03-4BFE-B185-3D77768DC90C}")
        guid_32bpp_rgba = _guid("{F5C7AD2D-6A8D-43DD-A7A8-A29935261A20}")
        guid_128bpp_rgba_float = _guid("{6FDDC324-4E03-4BFE-B185-3D77768DC929}")

        factory = c_void_p()
        hr_f = ole32.CoCreateInstance(
            byref(clsid_factory), None, _CLSCTX_INPROC_SERVER, byref(iid_factory), byref(factory)
        )
        if hr_f != 0 or not factory.value:
            return None
        com_objs.append(factory)
        f_vt = ctypes.cast(factory, POINTER(POINTER(c_void_p))).contents

        # CreateDecoderFromFilename (slot 3)
        create_dec = WINFUNCTYPE(
            c_int32, c_void_p, c_wchar_p, c_void_p, wintypes.DWORD, c_uint32, POINTER(c_void_p)
        )(f_vt[3])
        decoder = c_void_p()
        if (
            create_dec(
                factory, str(p), None, _GENERIC_READ, _WICDecodeMetadataCacheOnDemand, byref(decoder)
            )
            != 0
            or not decoder.value
        ):
            return None
        com_objs.append(decoder)
        d_vt = ctypes.cast(decoder, POINTER(POINTER(c_void_p))).contents

        # GetFrame(0) (slot 13)
        frame = c_void_p()
        if WINFUNCTYPE(c_int32, c_void_p, c_uint32, POINTER(c_void_p))(d_vt[13])(decoder, 0, byref(frame)) != 0 or not frame.value:
            return None
        com_objs.append(frame)

        fr_vt = ctypes.cast(frame, POINTER(POINTER(c_void_p))).contents
        w = c_uint32()
        h = c_uint32()
        if WINFUNCTYPE(c_int32, c_void_p, POINTER(c_uint32), POINTER(c_uint32))(fr_vt[3])(frame, byref(w), byref(h)) != 0:
            return None
        orig_w, orig_h = int(w.value), int(h.value)
        if orig_w <= 0 or orig_h <= 0:
            return None

        # Native pixel format GUID (slot 4)
        src_fmt = GUID()
        WINFUNCTYPE(c_int32, c_void_p, POINTER(GUID))(fr_vt[4])(frame, byref(src_fmt))
        guid_buf = (c_wchar * 40)()
        ole32.StringFromGUID2(byref(src_fmt), guid_buf, 40)
        fmt_str = guid_buf.value.upper()

        is_hdr = _is_hdr_or_wide_pixel_format(ctypes, ole32, factory, f_vt, src_fmt, fmt_str, com_objs)
        has_alpha = (not is_hdr) and (fmt_str in _SDR_ALPHA_FMT_GUIDS)

        source_obj = frame
        out_w, out_h = orig_w, orig_h
        if max_dim is not None and max_dim > 0 and max(orig_w, orig_h) > max_dim:
            scale = float(max_dim) / float(max(orig_w, orig_h))
            out_w = max(1, int(round(orig_w * scale)))
            out_h = max(1, int(round(orig_h * scale)))
            # CreateBitmapScaler (slot 11)
            scaler = c_void_p()
            if WINFUNCTYPE(c_int32, c_void_p, POINTER(c_void_p))(f_vt[11])(factory, byref(scaler)) == 0 and scaler.value:
                com_objs.append(scaler)
                sc_vt = ctypes.cast(scaler, POINTER(POINTER(c_void_p))).contents
                # IWICBitmapScaler::Initialize (slot 8)
                init_scaler = WINFUNCTYPE(
                    c_int32, c_void_p, c_void_p, c_uint32, c_uint32, c_uint32
                )(sc_vt[8])
                if init_scaler(scaler, frame, out_w, out_h, _WICBitmapInterpolationModeFant) == 0:
                    source_obj = scaler
                else:
                    out_w, out_h = orig_w, orig_h

        # CreateFormatConverter (slot 10)
        converter = c_void_p()
        if WINFUNCTYPE(c_int32, c_void_p, POINTER(c_void_p))(f_vt[10])(factory, byref(converter)) != 0 or not converter.value:
            return None
        com_objs.append(converter)
        cv_vt = ctypes.cast(converter, POINTER(POINTER(c_void_p))).contents

        if is_hdr:
            target_guid = guid_128bpp_rgba_float
        elif has_alpha:
            target_guid = guid_32bpp_rgba
        else:
            target_guid = guid_24bpp_rgb

        # IWICFormatConverter::Initialize (slot 8)
        init_conv = WINFUNCTYPE(
            c_int32, c_void_p, c_void_p, POINTER(GUID), c_uint32, c_void_p, c_double, c_uint32
        )(cv_vt[8])
        if (
            init_conv(
                converter,
                source_obj,
                byref(target_guid),
                _WICBitmapDitherTypeNone,
                None,
                0.0,
                _WICBitmapPaletteTypeCustom,
            )
            != 0
        ):
            return None

        # CopyPixels (slot 7)
        copy_pixels = WINFUNCTYPE(c_int32, c_void_p, c_void_p, c_uint32, c_uint32, c_void_p)(cv_vt[7])

        if is_hdr:
            stride = out_w * 16  # 4 x float32
            buf_size = stride * out_h
            buf = (c_float * (out_w * out_h * 4))()
            if copy_pixels(converter, None, stride, buf_size, buf) != 0:
                return None
            f_arr = np.frombuffer(buf, dtype=np.float32).reshape((out_h, out_w, 4))
            u8 = _tone_map_hdr_float_to_srgb_u8(f_arr)
            return Image.fromarray(u8, mode="RGB")

        bpp = 4 if has_alpha else 3
        stride = out_w * bpp
        buf_size = stride * out_h
        buf = (c_ubyte * buf_size)()
        if copy_pixels(converter, None, stride, buf_size, buf) != 0:
            return None
        arr = np.frombuffer(buf, dtype=np.uint8).reshape((out_h, out_w, bpp))
        mode = "RGBA" if has_alpha else "RGB"
        return Image.fromarray(np.ascontiguousarray(arr), mode=mode)
    except Exception:
        return None
    finally:
        for obj in reversed(com_objs):
            try:
                vt = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
                WINFUNCTYPE(c_uint32, c_void_p)(vt[2])(obj)
            except Exception:
                pass
        if coinit_ok and ole32 is not None:
            try:
                ole32.CoUninitialize()
            except Exception:
                pass
