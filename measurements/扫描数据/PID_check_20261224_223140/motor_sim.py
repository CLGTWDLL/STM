"""Exercise the unmodified board firmware against memory-only mock peripherals."""
from pathlib import Path
import subprocess,tempfile
d=Path(__file__).resolve().parent
fw=d.parents[1]/'STM_Soft/stm32h7_self_controller'
core=fw/'Core'
mock=fw/'tests/approach'
src=(mock/'approach_test.c').read_text()
needle='    if (CASE("lab-rails"))'
case=r"""
    if (CASE("motor") || CASE("trip")){
        one(CMD_SET_ADC_RANGE,3,ERR_OK);
        raw=32790;
        write_le16(p,32768-640);
        write_le32(p+4,1);
        p[20]=255; write_le16(p+21,15);
        unsigned t=now_us;
        command(CMD_APPROACH_START,p,25,ERR_OK);
        unsigned prior=32768;
        int old=0;
        printf("t_us,relative_half_steps,z_code\n");
        for(int i=0;i<900000;i++){
            poll_after(10);
            unsigned z=ad5761_code(DAC_Z);
            int pos=stepper_position();
            if(z!=prior||pos!=old) printf("%u,%d,%u\n",now_us-t,pos,z);
            prior=z;old=pos;
            assert(pos==0||pos==-1);
            if(pos==-1 && CASE("trip")){
                raw=34800;
                expect_stop(5,-1);
                return 0;
            }
            if(status[1]==2 && telemetry[19]==0)break;
        }
        assert(status[1]==2 && telemetry[19]==0 && old==-1 && prior==0 && !stepper_running());
        return 0;
    }
"""
assert src.count(needle)==1
files="crosstalk drv_ad5761 drv_adc drv_ads8685 drv_stepper pa4_saw proto_usb stm_engine".split()
with tempfile.TemporaryDirectory() as tmp:
    c=Path(tmp)/'fixture.c';exe=c.with_suffix('.exe')
    c.write_text(src.replace(needle,case+needle))
    subprocess.run(['cc','-O2','-std=c11','-DXTALK_TEST','-DPA4_TEST','-DSTM_LAB=1','-I',mock,'-I',core/'Inc','-I',core/'Src',c,*[core/'Src'/(s+'.c') for s in files],'-lm','-o',exe],check=True)
    for task in ['motor','trip']:
        with (d/(task+'_sim.csv')).open('w') as file:
            subprocess.run([exe,task],stdout=file,check=True,timeout=15)
        print(task,'passed')
