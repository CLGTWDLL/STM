"""Offline design experiment only. Compiles a temporary mock build. No serial or flash access."""
from pathlib import Path
import subprocess,tempfile
d=Path(__file__).resolve().parent
fw=d.parents[1]/'STM_Soft/stm32h7_self_controller'
core=fw/'Core'
mock=fw/'tests/approach'
src=(mock/'approach_test.c').read_text()
eng=(core/'Src/stm_engine.c').read_text()
def change(before,after):
    global eng
    assert eng.count(before)==1
    eng=eng.replace(before,after)
change('Z_MIN = STM_LAB ? 0 : 10000, Z_MAX = STM_LAB ? UINT16_MAX : 50000','Z_MIN = 32768, Z_MAX = 58982')
change('Z_COARSE_STEP = 100, Z_FINE_STEP = 10','Z_COARSE_STEP = 32, Z_FINE_STEP = 2')
change('    int64_t end = stepper_position() + (int64_t)direction * max_steps;', '''    if (length!=25 || direction!=-1 || interval!=1 || max_steps!=1 ||
        ad5761_code(DAC_Z)!=Z_MIN) return ERR_BAD_ARG;
    int64_t end = stepper_position() + (int64_t)direction * max_steps;''')
change('            approach_lock();','''            /* Emulator only. Record a candidate, retract and stop with a distinct reason. */
            guard.reason = 14;
            ad5761_write(DAC_Z, Z_MIN);
            stop_motion();''')
eng='#ifndef MOCK_BOUNDED_TEST\n#error offline fixture only\n#endif\n'+eng
needle='    if (CASE("lab-rails"))'
case=r"""
    {
        one(CMD_SET_ADC_RANGE,3,ERR_OK);
        raw=32790;
        write_le16(p,32768-640);
        write_le32(p+4,1);
        p[20]=255; write_le16(p+21,15);
        if(CASE("reject")){
            write_le32(p+4,2);
            command(CMD_APPROACH_START,p,25,ERR_BAD_ARG);
            write_le32(p+4,1);p[20]=1;
            command(CMD_APPROACH_START,p,25,ERR_BAD_ARG);
            assert(!stepper_running() && !stepper_position() && ad5761_code(DAC_Z)==32768);
            puts("budget and direction rejected");
            return 0;
        }
        if(CASE("offset"))raw=33150;
        command(CMD_APPROACH_START,p,25,ERR_OK);
        unsigned prior=32768,maxz=32768;
        int old=0;
        for(int i=0;i<1300000;i++){
            poll_after(10);
            unsigned z=ad5761_code(DAC_Z);
            int pos=stepper_position();
            assert(z>=32768 && z<=58982 && z<=prior+32 && telemetry[19]!=4);
            assert(pos==0||pos==-1);
            if(pos!=old)assert(z==32768 && old==0 && maxz==58982);
            if(z>maxz)maxz=z;
            if(CASE("hit0") && z>=46000)raw=33450;
            if(CASE("hit1") && pos==-1 && z>=46000)raw=33450;
            if(CASE("adc") && z>=46000)raw=65535;
            if(CASE("trip") && pos==-1)raw=34800;
            prior=z;old=pos;
            if(status[0]==9 && status[1] && (telemetry[19]==0||telemetry[19]==7))break;
        }
        int reason=CASE("none")?2:CASE("offset")?10:CASE("adc")?3:CASE("trip")?5:14;
        int expected=(CASE("none")||CASE("trip")||CASE("hit1"))?-1:0;
        printf("%s,%d,%d,%u,%u,%u\n",test,status[1],old,maxz,prior,telemetry[19]);
        fflush(stdout);
        assert(status[1]==reason && old==expected && prior==32768 && !stepper_running());
        assert(telemetry[19]==((reason==2||reason==14)?0:7));
        return 0;
    }
"""
needle='#if STM_LAB\n    if (CASE("lab-rails"))'
assert src.count(needle)==1
files="crosstalk drv_ad5761 drv_adc drv_ads8685 drv_stepper pa4_saw proto_usb".split()
with tempfile.TemporaryDirectory() as tmp:
    c=Path(tmp)/'fixture.c';exe=c.with_suffix('.exe')
    c.write_text(src.replace(needle,case+needle))
    engine=Path(tmp)/'mock_engine.c';engine.write_text(eng)
    subprocess.run(['cc','-O2','-std=c11','-DXTALK_TEST','-DPA4_TEST','-DSTM_LAB=0','-DMOCK_BOUNDED_TEST','-I',mock,'-I',core/'Inc','-I',core/'Src',c,engine,*[core/'Src'/(s+'.c') for s in files],'-lm','-o',exe],check=True)
    subprocess.run([exe,'reject'],check=True,timeout=10)
    with (d/'bounded_sim.csv').open('w') as log:
        print('case,reason,relative_half_steps,maxZ,finalZ,state',file=log)
        for task in ['none','hit0','hit1','trip','adc','offset']:
            res=subprocess.run([exe,task],stdout=subprocess.PIPE,text=True,timeout=10)
            print(res.stdout,end='',flush=True)
            res.check_returncode()
            log.write(res.stdout)

