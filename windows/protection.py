"""Chiffrement des secrets locaux avec la protection intégrée de Windows (DPAPI).

Les données chiffrées ne peuvent être déchiffrées que par la même session Windows sur le même ordinateur :
un fichier copié sur une clé USB ou un autre PC est inutilisable. Hors Windows (tests), rien n'est chiffré."""
import base64
import ctypes
import sys

ENTROPIE = b"StockSalimata|Ya2Prod|jetons"
DISPONIBLE = sys.platform.startswith("win")


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(b):
    buf = ctypes.create_string_buffer(b, len(b))
    return _Blob(len(b), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def _call(fn_name, data):
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    src, _k1 = _blob(data)
    ent, _k2 = _blob(ENTROPIE)
    out = _Blob()
    fn = getattr(crypt32, fn_name)
    args = (ctypes.byref(src), None, ctypes.byref(ent), None, None, 0x01, ctypes.byref(out))   # 0x01 = UI_FORBIDDEN
    if fn_name == "CryptProtectData":
        args = (ctypes.byref(src), "StockSalimata", ctypes.byref(ent), None, None, 0x01, ctypes.byref(out))
    if not fn(*args):
        raise OSError("DPAPI : opération refusée")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)


def protect(text):
    """Texte → chaîne « dpapi:<base64> » (ou None si DPAPI indisponible)."""
    if not DISPONIBLE:
        return None
    return "dpapi:" + base64.b64encode(_call("CryptProtectData", text.encode("utf-8"))).decode()


def unprotect(value):
    if not (isinstance(value, str) and value.startswith("dpapi:")):
        return None
    return _call("CryptUnprotectData", base64.b64decode(value[6:])).decode("utf-8")
