"""Print Voicemeeter Banana levels for the bridge paths, to see where audio stops.
   py -3 scripts\\vm_levels.py [seconds]"""
import ctypes, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bridge.audio import voicemeeter_dir  # noqa: E402
DLL = os.path.join(voicemeeter_dir(), "VoicemeeterRemote64.dll")
vm = ctypes.WinDLL(DLL); vm.VBVMR_Login()
def lvl(kind, chans):
    best = 0.0
    for c in chans:
        f = ctypes.c_float(); vm.VBVMR_GetLevel(kind, c, ctypes.byref(f)); best = max(best, f.value)
    return best
PATHS = {"VAIO in (call->)": (0, range(6, 14)), "AUX in (Duet->)": (0, range(14, 22)),
         "B1 out (Duet mic)": (3, range(24, 32)), "B2 out (call mic)": (3, range(32, 40))}
peak = {k: 0.0 for k in PATHS}
end = time.time() + float(sys.argv[1] if len(sys.argv) > 1 else 10)
while time.time() < end:
    vm.VBVMR_IsParametersDirty()
    for k, (t, ch) in PATHS.items(): peak[k] = max(peak[k], lvl(t, ch))
    time.sleep(0.05)
vm.VBVMR_Logout()
for k, v in peak.items(): print(f"{k:20s} peak {v:.4f}  {'#' * int(min(v, 1) * 40)}")
