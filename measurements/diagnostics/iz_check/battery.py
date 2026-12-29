"""Read-only stationary comparison with system power metadata. No output commands.
Requires the current controller to be idle and released by the regular host.
"""
from pathlib import Path
import ctypes, json, sys
from datetime import datetime
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'atomic_check'))
import observe
class Status(ctypes.Structure):
    _fields_=[('line',ctypes.c_ubyte),('flag',ctypes.c_ubyte),('pct',ctypes.c_ubyte),('reserved',ctypes.c_ubyte),
              ('left',ctypes.c_ulong),('full',ctypes.c_ulong)]
def source():
    s=Status()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)):raise OSError('power status')
    return dict(time=datetime.now().astimezone().isoformat(),ac=s.line,percent=s.pct)
def main(rate):
    if rate not in (79,93,97):raise ValueError('rate')
    status=source()
    if status['ac']!=0:raise RuntimeError('battery-only comparison')
    observe.HERE=HERE
    log=HERE/f"power_{rate}_{datetime.now():%H%M%S}.json"
    info=dict(before=status)
    try:
        dest=observe.capture(rate,40 if rate==93 else 12)
        info['run']=dest.name
    finally:
        info['after']=source()
        log.write_text(json.dumps(info,indent=2),'utf8')
if __name__=='__main__':main(int(sys.argv[1]))
