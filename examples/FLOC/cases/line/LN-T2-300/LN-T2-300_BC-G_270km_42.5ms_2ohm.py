"""FLOC data set, record LN-T2-300_BC-G_270km_42.5ms_2ohm.
Set: line. Configuration: LN-T2-300. Fault: BC-G at 270 km, Rf = 2 ohm, inception at 42.5 ms.
Run from any folder:  python LN-T2-300_BC-G_270km_42.5ms_2ohm.py [output folder]
Writes COMTRADE 2013 (BINARY, 16 bit) at 4, 10 and 20 kHz for both line terminals.
"""
import os
import sys
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
import scenarios as S  # noqa: E402

TAG = "LN-T2-300_BC-G_270km_42.5ms_2ohm"
CONFIG, FAULT, X_KM, RF_OHM, T_FAULT_MS = "LN-T2-300", "BC-G", 270.0, 2.0, 42.5

if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.getcwd(), "comtrade", "line", CONFIG)
    os.makedirs(out, exist_ok=True)
    xml = os.path.join(out, CONFIG + ".xml")
    S.build_xml(CONFIG, xml)
    res = S.simulate(xml, FAULT, X_KM, RF_OHM, t_fault_ms=T_FAULT_MS, duration_ms=T_FAULT_MS + 25.0,
                     switch=S.FAULT_SWITCH.get(CONFIG, "S4"))
    for fs in (4000, 10000, 20000):
        S.write_comtrade(res, out, TAG, fs=fs, bits=16, noise_lsb=3.0, seed=zlib.crc32(TAG.encode()) % 1000)
