"""Run the real H2 C command handler against the project's in-memory hardware mocks."""
import json, tempfile, subprocess, hashlib
from pathlib import Path
HERE=Path(__file__).resolve().parent
FW=HERE.parents[1]/'stm32h7_self_controller'
MOCK=FW/'tests'/'approach'
CORE=FW/'Core'
CASES=('normal-return','over-current','rail-zero','range-error','disconnect','close-port','stop','no-host')
SOURCES='crosstalk drv_ad5761 drv_adc drv_ads8685 drv_stepper pa4_saw proto_usb stm_engine'.split()

def run():
    with tempfile.TemporaryDirectory() as temp:
        exe=Path(temp)/'native_test.exe'
        subprocess.run(['gcc','-std=c11','-O2','-DXTALK_TEST','-DPA4_TEST','-I',MOCK,'-I',CORE/'Inc',
            '-I',CORE/'Src',HERE/'engine_test.c',*(CORE/'Src'/(s+'.c') for s in SOURCES),'-lm','-o',exe],
            check=True,timeout=40)
        def cases(path,names):
            tests=[]
            for case in names:
                proc=subprocess.run([path,case],text=True,capture_output=True,timeout=8)
                if proc.returncode:raise RuntimeError((case,proc.returncode,proc.stdout,proc.stderr))
                result=json.loads(proc.stdout)
                if result['case']!=case:raise RuntimeError('case mismatch')
                tests.append(result)
            return tests
        tests=cases(exe,CASES)
        guarded=Path(temp)/'proposed_test.exe'
        subprocess.run(['gcc','-std=c11','-O2','-DXTALK_TEST','-DPA4_TEST','-I',MOCK,'-I',CORE/'Inc',
            '-I',CORE/'Src',HERE/'guard_test.c',HERE/'return_model.c',
            *(CORE/'Src'/(s+'.c') for s in SOURCES if s!='stm_engine'),'-lm','-o',guarded],
            check=True,timeout=40)
        proposed=cases(guarded,CASES+('negative-over','unknown-gap','initial-high','initial-bad','clock-wrap'))
    out=dict(simulation_only=True,source_sha256=hashlib.sha256((CORE/'Src'/'stm_engine.c').read_bytes()).hexdigest(),tests=tests,proposed=proposed)
    (HERE/'engine_results.json').write_text(json.dumps(out,indent=2),'utf8')
    return out
if __name__=='__main__':print(json.dumps(run()))
