"""Write one stand alone script per record (cases/<set>/<config>/<tag>.py) from the label files."""
import glob
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = '''"""FLOC data set, record {tag}.
Set: {set}. Configuration: {config}. Fault: {fault} at {x_km:g} km, Rf = {rf:g} ohm, inception at {t:g} ms.
Run from any folder:  python {tag}.py [output folder]
Writes COMTRADE 2013 (BINARY, 16 bit) at 4, 10 and 20 kHz for both line terminals.
"""
import os
import sys
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
import scenarios as S  # noqa: E402

TAG = "{tag}"
CONFIG, FAULT, X_KM, RF_OHM, T_FAULT_MS = "{config}", "{fault}", {x_km!r}, {rf!r}, {t!r}

if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.getcwd(), "comtrade", "{set}", CONFIG)
    os.makedirs(out, exist_ok=True)
    xml = os.path.join(out, CONFIG + ".xml")
    S.build_xml(CONFIG, xml)
    res = S.simulate(xml, FAULT, X_KM, RF_OHM, t_fault_ms=T_FAULT_MS, duration_ms=T_FAULT_MS + 25.0,
                     switch=S.FAULT_SWITCH.get(CONFIG, "S4"))
    for fs in (4000, 10000, 20000):
        S.write_comtrade(res, out, TAG, fs=fs, bits=16, noise_lsb=3.0, seed=zlib.crc32(TAG.encode()) % 1000)
'''

if __name__ == "__main__":
    n = 0
    for lp in sorted(glob.glob(os.path.join(HERE, "comtrade", "*", "*", "*_labels.json"))):
        lab = json.load(open(lp))
        st = os.path.basename(os.path.dirname(os.path.dirname(lp)))
        tag = os.path.basename(lp)[:-len("_labels.json")]
        d = os.path.join(HERE, "cases", st, lab["config"])
        os.makedirs(d, exist_ok=True)
        open(os.path.join(d, tag + ".py"), "w").write(TEMPLATE.format(
            tag=tag, set=st, config=lab["config"], fault=lab["fault"], x_km=lab["x_km"], rf=lab["rf"], t=lab["t_fault_ms"]))
        n += 1
    print(n, "scripts")
