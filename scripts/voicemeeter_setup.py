"""Start Voicemeeter Banana and set the bridge routing through its Remote API.

  VAIO strip ("VoiceMeeter Input", the call's incoming audio) -> B1 only  = Chrome mic ("VoiceMeeter Output")
  AUX strip  ("VoiceMeeter Aux Input", Duet's voice)          -> B2 only  = MicroSIP mic ("VoiceMeeter Aux Output")
  Hardware inputs -> nowhere; nothing to A1-A3, so this PC's own speakers and mic stay out of the loop.
Windows default devices are not touched.   Usage: py -3 scripts\\voicemeeter_setup.py [--check]
"""
import ctypes
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

DLL = os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), r"VB\Voicemeeter\VoicemeeterRemote64.dll")
BANANA = 2
HW = (0, 1, 2)          # Banana: strips 0-2 hardware, 3 VAIO, 4 AUX
VAIO, AUX = 3, 4
WANT = {}
for s in HW:
    WANT.update({f"Strip[{s}].{b}": 0.0 for b in ("A1", "A2", "A3", "B1", "B2")})
WANT.update({f"Strip[{VAIO}].{b}": v for b, v in zip(("A1", "A2", "A3", "B1", "B2"), (0, 0, 0, 1, 0))})
WANT.update({f"Strip[{AUX}].{b}": v for b, v in zip(("A1", "A2", "A3", "B1", "B2"), (0, 0, 0, 0, 1))})
WANT.update({f"Strip[{s}].Mute": 0.0 for s in (VAIO, AUX)})
WANT.update({f"Bus[{b}].Mute": 0.0 for b in (3, 4)})   # B1, B2
WANT["Bus[0].Mute"] = 1.0                                # A1 only clocks the engine; never audible
# Voicemeeter's engine only runs while A1 has an output device, and that device's clock paces
# every cable. A1 is muted, so nothing is ever heard on it. Virtual output devices give an
# irregular clock (measured ~29% dropouts); real hardware measured 0%. Some hardware (HDMI audio
# on a sleeping display) stalls when idle, so the script checks that audio really flows.
VIRTUAL_RE = re.compile(r"voicemeeter|vb-audio|cable|steam streaming|virtual|broadcast|remote audio", re.I)


def configured_clock_devices() -> list[str]:
    """[audio] clock_devices from config.toml; empty means pick automatically."""
    env = os.environ.get("DUET_VM_CLOCK_DEVICES")
    if env:
        return [d.strip() for d in env.split(";") if d.strip()]
    try:
        from bridge.config import CONFIG_PATH, load_config
        if os.path.exists(CONFIG_PATH):
            return list(load_config().get("audio", {}).get("clock_devices", []))
    except Exception:  # noqa: BLE001
        pass
    return []


def hardware_outputs(vm) -> list[str]:
    """WDM output devices Voicemeeter can see, minus virtual ones."""
    out = []
    n = vm.VBVMR_Output_GetDeviceNumber()
    for i in range(max(n, 0)):
        typ = ctypes.c_long()
        name = ctypes.create_unicode_buffer(512)
        hwid = ctypes.create_unicode_buffer(512)
        if vm.VBVMR_Output_GetDeviceDescW(i, ctypes.byref(typ), name, hwid) == 0 and typ.value == 3:  # 3 = WDM
            if name.value and not VIRTUAL_RE.search(name.value) and name.value not in out:
                out.append(name.value)
    return out


def aux_flows(vm) -> bool:
    """Speak a short word into the AUX cable and check it reaches Voicemeeter (a stalled clock shows 0).
    Safe while the phone is still ringing: nothing hears the AUX path until the call is answered."""
    import subprocess, threading
    peak = [0.0]
    stop = threading.Event()

    def sample():
        while not stop.is_set():
            vm.VBVMR_IsParametersDirty()
            for c in range(14, 22):
                f = ctypes.c_float(); vm.VBVMR_GetLevel(0, c, ctypes.byref(f)); peak[0] = max(peak[0], f.value)
            time.sleep(0.02)
    t = threading.Thread(target=sample); t.start()
    ps = ("$v = New-Object -ComObject SAPI.SpVoice; $v.Volume = 40; "
          "$o = @($v.GetAudioOutputs()) | Where-Object { $_.GetDescription() -like 'VoiceMeeter Aux Input*' } | Select-Object -First 1; "
          "if ($o) { $v.AudioOutput = $o; [void]$v.Speak('check') }")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=20,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    time.sleep(0.3); stop.set(); t.join()
    return peak[0] > 0.001


def main() -> int:
    vm = ctypes.WinDLL(DLL)
    if vm.VBVMR_Login() not in (0, 1):
        sys.exit("Voicemeeter Remote login failed")
    try:
        t = ctypes.c_long()
        if vm.VBVMR_GetVoicemeeterType(ctypes.byref(t)) != 0:
            import subprocess
            subprocess.Popen([os.path.join(os.path.dirname(DLL), "voicemeeterpro.exe")])
            for _ in range(80):
                time.sleep(0.25)
                if vm.VBVMR_GetVoicemeeterType(ctypes.byref(t)) == 0:
                    break
        if t.value != BANANA:
            sys.exit(f"Voicemeeter type {t.value} running; Banana (2) is needed for the AUX strip and B2 bus")
        time.sleep(0.5)
        vm.VBVMR_IsParametersDirty()
        if "--check" not in sys.argv:
            for k, v in WANT.items():
                vm.VBVMR_SetParameterFloat(k.encode(), ctypes.c_float(float(v)))
            time.sleep(0.3)
        bad = []
        for _ in range(20):
            vm.VBVMR_IsParametersDirty()
            bad = []
            for k, v in WANT.items():
                f = ctypes.c_float()
                vm.VBVMR_GetParameterFloat(k.encode(), ctypes.byref(f))
                if abs(f.value - v) > 0.01:
                    bad.append((k, f.value, v))
            if not bad:
                break
            time.sleep(0.1)
        def set_clock(dev):
            vm.VBVMR_SetParameterStringW(b"Bus[0].device.wdm", ctypes.c_wchar_p(dev))
            sr = ctypes.c_float()
            for _ in range(20):
                time.sleep(0.25)
                vm.VBVMR_IsParametersDirty()
                vm.VBVMR_GetParameterFloat(b"Bus[0].device.sr", ctypes.byref(sr))
                if sr.value > 0:
                    return True
            return False

        CLOCK_DEVICES = configured_clock_devices() or hardware_outputs(vm)
        cur = ctypes.create_unicode_buffer(512)
        vm.VBVMR_GetParameterStringW(b"Bus[0].device.name", cur)
        current = next((d for d in CLOCK_DEVICES if cur.value and (d.startswith(cur.value) or cur.value.startswith(d))), None)
        clock = None
        if current and aux_flows(vm):
            clock = current                       # audio really flows: keep it, no engine restart
        elif "--check" not in sys.argv:
            # Other devices first; re-selecting the stalled one last (that alone often revives it).
            for dev in [d for d in CLOCK_DEVICES if d != current] + ([current] if current else []):
                if set_clock(dev) and aux_flows(vm):
                    clock = dev
                    break
        if not clock:
            bad.append(("audio clock: no output device passes audio (all off or unplugged?)", 0, CLOCK_DEVICES))
        else:
            print(f"audio verified flowing, clocked by {clock}")
        for k, got, want in bad:
            print(f"MISMATCH {k}: {got} (want {want})")
        print("routing OK" if not bad else "routing NOT as expected")
        return 0 if not bad else 1
    finally:
        vm.VBVMR_Logout()


if __name__ == "__main__":
    sys.exit(main())
