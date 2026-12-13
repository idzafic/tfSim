"""FLOC data set, record IBR-IBR_A-G_145km_42.5ms_100ohm.
Set: rf. Configuration: IBR-IBR. Fault: A-G at 145 km, Rf = 100 ohm, inception at 42.5 ms.
Run from any folder:  python IBR-IBR_A-G_145km_42.5ms_100ohm.py [output folder]
Writes COMTRADE 2013 (BINARY, 16 bit) at 4, 10 and 20 kHz for both line terminals.
"""
import os
import sys
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
import scenarios as S  # noqa: E402

TAG = "IBR-IBR_A-G_145km_42.5ms_100ohm"
CONFIG, FAULT, X_KM, RF_OHM, T_FAULT_MS = "IBR-IBR", "A-G", 145, 100.0, 42.5

if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.getcwd(), "comtrade", "rf", CONFIG)
    os.makedirs(out, exist_ok=True)
    xml = os.path.join(out, CONFIG + ".xml")
    S.build_xml(CONFIG, xml)
    res = S.simulate(xml, FAULT, X_KM, RF_OHM, t_fault_ms=T_FAULT_MS, duration_ms=T_FAULT_MS + 25.0,
                     switch=S.FAULT_SWITCH.get(CONFIG, "S4"))
    for fs in (4000, 10000, 20000):
        S.write_comtrade(res, out, TAG, fs=fs, bits=16, noise_lsb=3.0, seed=zlib.crc32(TAG.encode()) % 1000)
