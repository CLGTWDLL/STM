"""Offline only. Inject a held ADC background into the firmware's host-side fixture."""
from pathlib import Path
import subprocess, tempfile, statistics, csv
d=Path(__file__).resolve().parent
fw=d.parents[1]/'STM_Soft/stm32h7_self_controller'
core=fw/'Core'
mock=fw/'tests/approach'
with (d/'idle_223152.csv').open() as f:
    rows=list(csv.DictReader(f))[10:]
center=round(statistics.median(float(r['measured']) for r in rows))
assert center==32790
insert=r"""
    if (CASE("replay")){
        float k[3];
        unsigned c;
        assert(scanf("%f %f %f %u",k,k+1,k+2,&c)==4);
        one(CMD_SET_ADC_RANGE,3,ERR_OK);
        command(CMD_DAC_SET_ONE,(uint8_t[]){DAC_X,0x48,0x81},3,ERR_OK);
        command(CMD_DAC_SET_ONE,(uint8_t[]){DAC_Y,0xb8,0x7e},3,ERR_OK);
        uint8_t cfg[17]={0};
        memcpy(cfg,k,12); write_le16(cfg+12,32768-640);
        cfg[14]=1; write_le16(cfg+15,3000);
        raw=c;
        assert(ad5761_code(DAC_Z)==32768);
        command(CMD_PID_CFG,cfg,17,ERR_OK);
        unsigned start=now_us, last=0;
        unsigned prev=32768;
        for (unsigned i=0;i<120000;i++){
            poll_after(10);
            unsigned z=ad5761_code(DAC_Z);
            if(z!=prev || now_us-start>=last+10000){
                printf("%u,%u\n",now_us-start,z);
                last=now_us-start; prev=z;
            }
            if(now_us-start>1000000)break;
        }
        assert(telemetry[19]==4 && stepper_position()==0);
        return 0;
    }
"""
src=(mock/'approach_test.c').read_text()
needle='    if (CASE("lab-rails"))'
assert src.count(needle)==1
files="crosstalk drv_ad5761 drv_adc drv_ads8685 drv_stepper pa4_saw proto_usb stm_engine".split()
with tempfile.TemporaryDirectory() as tmp, (d/'pid_sim.csv').open('w',newline='') as out:
    w=csv.writer(out); w.writerow('kp ki kd held_adc t_us Z_code command_V'.split())
    c=Path(tmp)/'fixture.c';exe=c.with_suffix('.exe')
    c.write_text(src.replace(needle,insert+needle))
    subprocess.run(['cc','-O2','-std=c11','-DXTALK_TEST','-DPA4_TEST','-DSTM_LAB=1','-I',mock,'-I',core/'Inc','-I',core/'Src',c,*[core/'Src'/(s+'.c') for s in files],'-lm','-o',exe],check=True)
    for k in [(0.05,0.02,0.001),(0.005,0.0002,0),(0.0001,0.00001,0),(0.0001,0,0)]:
        run=subprocess.run([exe,'replay'],input=' '.join(map(str,(*k,center)))+'\n',text=True,check=True,capture_output=True)
        a=[tuple(map(int,line.split(','))) for line in run.stdout.splitlines()]
        for t,z in a:w.writerow([*k,center,t,z,(z-32768)/3276.8])
        print(k,'8V us',next((t for t,z in a if z>=58982),None),'max',max(z for t,z in a),'last',a[-1],'first',a[:2])
