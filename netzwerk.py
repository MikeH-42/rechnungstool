"""Netzwerkbetrieb: Laufwerksbuchstaben in Netzwerkpfade übersetzen und Mehrfachnutzung verhindern.

Das Tool kann auf jedem PC im Netzwerk gestartet werden. Die Daten liegen zentral auf dem Netzlaufwerk.
- Ist ein Laufwerk (z. B. M:) auf einem PC anders oder gar nicht verbunden, wird der gemerkte
  Netzwerkpfad (\\\\server\\freigabe) benutzt. Gemerkt wird er auf einem PC, auf dem M: verbunden ist.
- Damit sich zwei PCs nicht gegenseitig Daten überschreiben (z. B. dieselbe Rechnungsnummer),
  darf das Tool immer nur auf einem PC gleichzeitig geöffnet sein. Das regelt eine Sperrdatei im Datenordner.
"""
import atexit
import json
import os
import socket
import threading
import time
from pathlib import Path, PureWindowsPath

import config

ZUORDNUNG_NAME = "netzlaufwerke.json"   # liegt im (gemeinsamen) Datenordner


def _zuordnung_datei():
    ordner = config.datenordner()
    return ordner / ZUORDNUNG_NAME if ordner else None
SPERRE_NAME = "in_benutzung.json"
SPERRE_GUELTIG = 120     # Sekunden ohne Lebenszeichen, danach gilt eine Sperre als verwaist
LEBENSZEICHEN = 30       # Sekunden


def rechnername():
    return os.environ.get("COMPUTERNAME") or socket.gethostname()


def benutzer():
    return os.environ.get("USERNAME") or os.environ.get("USER") or ""


# ---------------------------------------------------------------- Laufwerke

def _unc_von_laufwerk(laufwerk):
    """'M:' -> '\\\\server\\freigabe' (nur Windows), sonst ''."""
    if os.name != "nt":
        return ""
    try:
        import ctypes
        puffer = ctypes.create_unicode_buffer(1024)
        laenge = ctypes.c_ulong(len(puffer))
        if ctypes.windll.mpr.WNetGetConnectionW(laufwerk, puffer, ctypes.byref(laenge)) == 0:
            return puffer.value
    except Exception:
        pass
    return ""


def _zuordnung_lesen():
    try:
        return json.loads(_zuordnung_datei().read_text(encoding="utf-8"))
    except Exception:
        return {}


def unc_pfad(p):
    """'M:\\Ordner' -> '\\\\server\\freigabe\\Ordner', wenn M: ein verbundenes Netzlaufwerk ist, sonst ''."""
    if not p:
        return ""
    wp = PureWindowsPath(str(p))
    lw = wp.drive.upper()
    if len(lw) != 2:
        return ""
    unc = _unc_von_laufwerk(lw)
    if not unc:
        return ""
    rest = str(wp)[len(wp.drive):].lstrip("\\/")
    return unc.rstrip("\\") + ("\\" + rest if rest else "")


def datenordner_aufloesen(standort):
    """Datenordner aus standort.json: wie eingegeben, oder – falls das Laufwerk auf diesem PC fehlt –
    der dazu gemerkte Netzwerkpfad."""
    ordner = standort.get("datenordner")
    if not ordner:
        return None
    p = Path(ordner)
    lw = PureWindowsPath(str(ordner)).drive
    if len(lw) == 2 and not Path(lw + "\\").exists() and standort.get("unc"):
        return Path(standort["unc"])
    return p


def laufwerke_merken(*pfade):
    """Merkt sich für verbundene Netzlaufwerke den Netzwerkpfad (für PCs, auf denen M: fehlt)."""
    zuordnung = _zuordnung_lesen()
    geaendert = False
    for p in pfade:
        lw = PureWindowsPath(str(p)).drive.upper()
        if len(lw) != 2 or not Path(lw + "\\").exists():
            continue
        unc = _unc_von_laufwerk(lw)
        if unc and zuordnung.get(lw) != unc:
            zuordnung[lw] = unc
            geaendert = True
    if geaendert and _zuordnung_datei():
        try:
            _zuordnung_datei().write_text(json.dumps(zuordnung, indent=2, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass


def pfad(p):
    """Liefert einen auf diesem PC erreichbaren Pfad: M:\\... bleibt, wenn M: verbunden ist,
    sonst wird der gemerkte Netzwerkpfad eingesetzt."""
    if not p:
        return p
    wp = PureWindowsPath(str(p))
    lw = wp.drive.upper()
    if len(lw) != 2 or Path(lw + "\\").exists():
        return Path(p)
    unc = _zuordnung_lesen().get(lw)
    if not unc:
        return Path(p)
    rest = str(wp)[len(wp.drive):].lstrip("\\/")
    return Path(unc.rstrip("\\") + "\\" + rest)


# ---------------------------------------------------------------- Sperre

_sperrdatei = None
_stopp = threading.Event()


def _sperre_lesen(datei):
    try:
        return json.loads(datei.read_text(encoding="utf-8"))
    except Exception:
        return None


def _sperre_schreiben(datei):
    alt = _sperre_lesen(datei) or {}
    seit = alt.get("seit") if alt.get("rechner") == rechnername() else None
    daten = {"rechner": rechnername(), "benutzer": benutzer(), "pid": os.getpid(),
             "seit": seit or time.time(), "lebenszeichen": time.time()}
    tmp = datei.with_suffix(".tmp")
    tmp.write_text(json.dumps(daten, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, datei)


def sperre_belegen(datenordner):
    """Belegt das Tool für diesen PC. Liefert '' oder eine Fehlermeldung, wenn ein anderer PC es offen hat."""
    global _sperrdatei, _faden
    datei = Path(datenordner) / SPERRE_NAME
    alt = _sperre_lesen(datei)
    if alt and alt.get("rechner") != rechnername():
        alter = time.time() - float(alt.get("lebenszeichen", 0))
        if 0 <= alter < SPERRE_GUELTIG:
            wer = alt.get("rechner", "?") + (f" (Benutzer {alt['benutzer']})" if alt.get("benutzer") else "")
            return (f"Das Rechnungstool ist gerade auf dem PC {wer} geöffnet. "
                    f"Es darf immer nur auf einem PC gleichzeitig laufen, damit keine Rechnungsnummer doppelt vergeben wird. "
                    f"Bitte dort über „Beenden“ schließen und hier in etwa 2 Minuten erneut versuchen.")
    _sperre_schreiben(datei)
    _sperrdatei = datei
    if _faden is None:
        _faden = threading.Thread(target=_lebenszeichen, daemon=True)
        _faden.start()
        atexit.register(sperre_freigeben)
        _beim_fensterschliessen_freigeben()
    return ""


_faden = None


def _lebenszeichen():
    while not _stopp.wait(LEBENSZEICHEN):
        datei = _sperrdatei
        if datei is None:
            continue
        try:
            _sperre_schreiben(datei)
        except OSError:
            pass


def sperre_freigeben():
    global _sperrdatei
    datei, _sperrdatei = _sperrdatei, None
    if datei is None:
        return
    try:
        alt = _sperre_lesen(datei)
        if alt and alt.get("rechner") == rechnername():
            datei.unlink()
    except OSError:
        pass


_handler = None


def _beim_fensterschliessen_freigeben():
    """Unter Windows auch beim Schließen des schwarzen Fensters die Sperre aufheben."""
    global _handler
    if os.name != "nt":
        return
    try:
        import ctypes
        HANDLER = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)

        def handler(_ereignis):
            sperre_freigeben()
            return 0  # Windows beendet danach wie gewohnt

        _handler = HANDLER(handler)
        ctypes.windll.kernel32.SetConsoleCtrlHandler(_handler, True)
    except Exception:
        pass


def sperre_info():
    """Für die Anzeige: wer hat das Tool geöffnet."""
    return {"rechner": rechnername(), "benutzer": benutzer()}
