"""DAC, shared reference and connector fidelity built on Phase 2 SPICE transfer matrices."""
from dataclasses import dataclass
from itertools import product

import numpy as np
from scipy.fft import next_fast_len, rfft, irfft, rfftfreq

from phase3_common import (
    complex_response, integrate, p2_csv, p2_json, record_sources, tone_metrics,
    write_csv, write_json, write_rows,
)

AXES = ("x","y","z","s")
CHANNELS = ("X-Z","-Z-X","Y-Z","-Z-Y","BIAS")
REFS = ("U11","U8","U9","U7","U10")
CAPS = (1,10,100)
BANDS = (10,100,1000,11300,100000)
VREF = 2.5
LEVELS = 65536
# Name, ideal endpoints, 10 kHz NSD in nV/sqrt(Hz), 100 kHz RMS in uV.
DAC_RANGES = {
    "b10":(-10,10,80,35), "b5":(-5,5,70,25), "b3":(-3,3,35,15), "u10":(0,10,70,35),
    "u5":(0,5,45,15), "u16":(0,16,90,45), "u20":(0,20,110,45), "asym10":(-2.5,7.5,70,35),
}
MODES = {
    **{ch:tuple(row) for ch,row in zip(CHANNELS,np.eye(5))},
    "Xdiff":(1,-1,0,0,0),"Ydiff":(0,0,1,-1,0),
    "Zcm_X":(-.5,-.5,0,0,0),"Zcm_Y":(0,0,-.5,-.5,0),
}
CODES = {
    "zero":(0,0,0,0),
    "X1":(1,0,0,.1),
    "XeqZ5":(5,0,5,.1),
    "Z10_X1":(1,1,10,.5),
}


def dac_table():
    rows = []
    for key,(low,high,spot,rms) in DAC_RANGES.items():
        q = (high-low)/LEVELS
        rows.append({"range":key,"min_V":low,"max_V":high,"lsb_V":q,
                     "overrange_5pct_lsb_V":q*1.05,"quantization_uniform_RMS_V":q/np.sqrt(12),
                     "NSD_external_10k_V_sqrtHz":spot*1e-9,"external_100k_rms_V":rms*1e-6,
                     "INL_max_abs_LSB":4 if key in ("u16","u20") else 2,
                     "DNL_max_abs_LSB":1})
    write_rows("dac_datasheet_ranges","analytical",rows)
    write_json("piezo_datasheet_parameters","analytical",{
        "DAC_sources":record_sources("tmp/pdfs/AD5761RBRUZ.txt","Reference/AD5761RBRUZ.pdf"),
        "reference_sources":record_sources("tmp/pdfs/ADR421BRZ-REEL.txt","Reference/ADR421BRZ-REEL.pdf"),
        "AD5761RBRUZ":{"source":"ADI Chinese Rev. A, Tables 1, 2, 7 and Fig.69",
                        "bits":16,"ranges":rows,"external_ref_V":2.5,
                        "setting_time_to_1LSB_typ_max_us":{"20V_step":[9,12.5],"10V_step":[7.5,8.5],
                                                           "512_LSB_step":[5,None]},
                        "glitch_typ_nV_s":{"b10":8,"u5":1},"glitch_peak_typ_mV":{"b10":15,"u5":10},
                        "digital_feedthrough_typ_nV_s":.6,"DC_VOUT_output_R_ohm_typ":.5,
                        "internal_REFOUT_R_kohm_typ":25,"analog_load_test_min_ohm":[1000,2000],
                        "gain_output_TC_max_ppm_FSR_C_in_b10":3,"bipolar_zero_TC_max_uV_C":{"b3":2,"others":5},
                        "external_reference_noise_lowband_uV_pp_typ":15,"lowband_noise_note":"0.1–10 Hz Table 2 shared row, no range stated",
                        "THD_dBc_at_1k_typ":-87,"external_reference_enable_note":"External reference assumed and internal DAC references disabled by firmware, whose state is unknown."},
        "ADR421BRZ":{"source":"ADI Chinese Rev. H, Table 3, Figs.24–26 and 36",
                      "V_nominal":2.5,"initial_V_min_max":[2.499,2.501],"B_grade_ppm_C_typ_max":[1,3],
                      "noise_0p1_10Hz_uV_pp_typ":1.75,"noise_1kHz_nV_sqrtHz_typ":80,
                      "startup_settle_us_typ":10,"dc_load_regulation_ppm_per_mA_max":70,
                      "dc_output_R_equivalent_from_load_reg_ohm":.175,
                      "output_impedance_note":"Figure 36 has frequency-dependent magnitude; no constant wideband impedance or direct code resolution is specified.",
                      "pcb_C28_F":100e-9},
    })
    return rows


def code_to_voltage(v,key):
    low,high,*_ = DAC_RANGES[key]
    q = (high-low)/LEVELS
    return low + q*np.clip(np.rint((v-low)/q),0,LEVELS-1)


def response(cap,f,axis,channel):
    frame = p2_csv(f"D_ac_{cap}nF_{axis}")
    return complex_response(frame,f,f"{channel}_real_V_per_V",f"{channel}_imag_V_per_V")


def matrix(cap,f):
    return np.stack([np.stack([response(cap,f,axis,ch) for axis in AXES],axis=-1)
                     for ch in CHANNELS],axis=-2)


def fft_response(v,fs,cap,axis,ch,extra=None):
    f = rfftfreq(len(v),1/fs)
    h = response(cap,f,axis,ch)
    if extra is not None:
        h *= extra(f)
    return irfft(rfft(v)*h,n=len(v))


def sample_grid(line,min_n=8192,approx_rate=600000):
    n = 2*next_fast_len(int(max(min_n,np.ceil(approx_rate/line))/2))
    return np.arange(n)/(line*n),line*n


def triangle(phase):
    return 4*abs((phase+.25)%1-.5)-1


def staircases():
    rows = []
    for line,pixels in [*product((1,10,50),(256,512)),(1,1000),(100,500)]:
        for key,cap in product(("b10","b5","b3","u10"),CAPS):
            t,fs = sample_grid(line)
            vt = 1. if key=="u10" else 0.
            ideal = vt+triangle(t*line)
            holds = vt+triangle(np.floor(t*line*pixels+1e-10)/pixels)
            quant = code_to_voltage(holds,key)
            settle_tau = 5e-6/np.log(512)
            after = fft_response(quant,fs,cap,"x","X-Z",lambda f:1/(1+2j*np.pi*f*settle_tau))
            compare = (t*line>.05)&(t*line<.20)
            slope = lambda y: np.polyval(np.polyfit(t[compare],y[compare],1),t[compare])
            before_rms = float(np.std(quant[compare]-slope(quant)))
            after_rms = float(np.std(after[compare]-slope(after)))
            rows.append({"range":key,"line_frequency_Hz":line,"pixels_per_line":pixels,
                         "update_rate_Hz":line*pixels,"cap_nF":cap,"input_ripple_rms_V":before_rms,
                         "output_ripple_rms_V":after_rms,"ripple_change_dB":float(20*np.log10(after_rms/before_rms)),
                         "fundamental_error_V":float(abs(np.mean((after-ideal)[compare])))})
            if (line,pixels,key,cap)==(50,512,"b10",100):
                window = np.flatnonzero((t*line>.08)&(t*line<.105))
                write_csv("piezo_staircase_example","behavioral_sim",("time_s","ideal_V","DAC_V","output_V"),
                          zip(t[window],ideal[window],quant[window],after[window]))
    write_rows("piezo_staircase_metrics","behavioral_sim",rows)
    return rows


def glitches():
    fs,n = 2_000_000,32768
    f = rfftfreq(n,1/fs)
    t = np.arange(n)/fs
    hit = .002
    rows = []
    for key,area_nVs,peak_mV in (("b10",8,15),("u5",1,10)):
        area,peak = area_nVs*1e-9,peak_mV*1e-3
        width = area/peak
        pulse = fs*area*np.sinc(f*width)*np.exp(-2j*np.pi*f*(hit+width/2))
        for cap in CAPS:
            for ch in ("X-Z","-Z-X","BIAS"):
                axis = "s" if ch=="BIAS" else "x"
                out = irfft(pulse*response(cap,f,axis,ch),n=n)
                excursion = float(np.max(abs(out)))
                rows.append({"range":key,"cap_nF":cap,"channel":ch,"input_area_V_s":area,
                             "input_peak_V":peak,"inferred_rectangular_width_s":width,
                             "output_peak_abs_V":excursion,
                             "peak_change_dB":float(20*np.log10(excursion/peak)),
                             "output_signed_area_V_s":float(np.sum(out)/fs)})
                if (key,cap,ch)==("b10",100,"X-Z"):
                    mask = (t>=hit-5e-6)&(t<=hit+260e-6)
                    write_csv("piezo_glitch_example","behavioral_sim",("time_s","output_V"),
                              zip(t[mask]-hit,out[mask]))
    write_rows("piezo_major_carry_glitch","behavioral_sim",rows)
    return rows


def dynamic():
    rows = []
    projections = ("X-Z","-Z-X","Y-Z","-Z-Y","BIAS","Xdiff","Ydiff","Zcm_X","Zcm_Y")
    for hz in (1,10,50,100):
        t,fs = sample_grid(hz)
        f = rfftfreq(len(t),1/fs)
        phase = hz*t
        tri = triangle(phase)
        # One unit sine stimulus and same ideal DAC quantization used for both axes.
        sine = np.sin(2*np.pi*phase)
        coded_sine = code_to_voltage(sine,"b10")
        tri_fft, sin_fft = rfft(tri),rfft(coded_sine)
        interval = ((phase>.035)&(phase<.215))|((phase>.285)&(phase<.715))|((phase>.785)&(phase<.965))
        for cap in CAPS:
            for name in projections:
                axis = ("y" if name in ("Y-Z","-Z-Y","Ydiff") else "s" if name=="BIAS" else
                        "z" if name.startswith("Zcm") else "x")
                weights = np.array(MODES[name])
                h = sum(w*response(cap,f,axis,ch) for w,ch in zip(weights,CHANNELS) if w)
                dc = h[0].real
                if abs(dc) < .5:
                    raise ValueError(f"Unintended zero transfer for {name} {axis}")
                normalized = h/dc
                vo = irfft(tri_fft*normalized,n=len(t))
                delay = -float(np.angle(normalized[1]))/(2*np.pi*hz)
                aligned = irfft(tri_fft*normalized*np.exp(2j*np.pi*f*delay),n=len(t))
                v_sin = irfft(sin_fft*h,n=len(t))
                m,_=tone_metrics(v_sin,fs,hz)
                rows.append({"line_Hz":hz,"cap_nF":cap,"projection":name,"axis_test":axis,"input_peak_V":1,
                             "triangle_fundamental_phase_deg":float(np.angle(normalized[1],deg=True)),
                             "fundamental_delay_s":delay,"triangle_track_rms_V_per_V":float(np.sqrt(np.mean((vo[interval]-tri[interval])**2))),
                             "triangle_deskew_rms_V_per_V":float(np.sqrt(np.mean((aligned[interval]-tri[interval])**2))),
                             "corner_peak_loss_pct":float(max(0,1-np.max(abs(vo)))*100),
                             "sine_gain_V_per_V":m["amplitude_V_peak"],"sine_gain_vs_DC":m["amplitude_V_peak"]/abs(dc),
                             "sine_phase_excluding_polarity_deg":float(np.angle(normalized[1],deg=True)),
                             "sine_THD_first10_dBc":m["thd_dBc"]})
                if hz==100 and cap in (1,100) and name=="Xdiff":
                    mask = (phase>=.24)&(phase<=.26)
                    choose = np.flatnonzero(mask)[::max(1,int(sum(mask)/700))]
                    write_csv(f"piezo_triangle_corner_{cap}nF","behavioral_sim",
                              ("time_s","input_V","output_command_equivalent_V","deskew_V"),
                              zip(t[choose],tri[choose],vo[choose],aligned[choose]))
    write_rows("piezo_dynamic_tracking","behavioral_sim",rows)
    steps = []
    t = np.arange(16384)/1e6
    requested = (t>=.003).astype(float)-(t>=.012).astype(float)
    for cap in CAPS:
        mask = (t>=.003)&(t<.004)
        f = rfftfreq(len(t),1e-6)
        waves = []
        for name in ("Zcm_X","Zcm_Y","BIAS"):
            axis = "s" if name=="BIAS" else "z"
            h = sum(w*response(cap,f,axis,ch) for w,ch in zip(MODES[name],CHANNELS) if w)
            wave = irfft(rfft(requested)*h/h[0].real,n=len(t))
            waves.append(wave)
            clip = np.flatnonzero(mask)
            last = np.flatnonzero(abs(wave[clip]-1)>.001)
            good = clip[last[-1]+1] if len(last) and last[-1]+1<len(clip) else None
            steps.append({"projection":name,"cap_nF":cap,"input_step_V":1,
                          "settle_to_0p1pct_s":float(t[good]-.003) if good is not None else None,
                          "overshoot_pct":float(max(0,wave[clip].max()-1)*100)})
        write_csv(f"piezo_Z_step_{cap}nF","behavioral_sim",("time_s","request_V","Zcm_X_V","Zcm_Y_V","BIAS_sign_corrected_V"),
                  zip(t[mask]-.003,requested[mask],*(w[mask] for w in waves)))
    write_rows("piezo_Z_step_metrics","behavioral_sim",steps)
    return rows,steps


def calibrated_spectra(f,key):
    """Two explicitly fitted PSD envelopes from spot and band specifications."""
    low,high = .1,10.
    ref_target = (1.75e-6/6.6)**2
    a,b = np.linalg.solve([[1,.001],[high-low,np.log(high/low)]],[(80e-9)**2,ref_target])
    ref = a+b/f
    _,_,spot,rms = DAC_RANGES[key]

    def basis_integral(upper):
        # use kHz-normalized flicker basis to improve the matrix dimensions
        return [upper-low,1000*np.log(upper/low),(upper**3-low**3)/(3e10)]
    basis = [[1,.1,.01],basis_integral(high),basis_integral(1e5)]
    coeff = np.linalg.solve(basis,[(spot*1e-9)**2,(15e-6/6.6)**2,(rms*1e-6)**2])
    dac = coeff[0]+1000*coeff[1]/f+coeff[2]*(f/1e5)**2
    if np.min(dac)<0 or np.min(ref)<0:
        raise ValueError(f"Invalid nonnegative PSD fit for {key}")
    return ref,dac


def budget():
    f = np.unique(np.r_[np.geomspace(.1,1e5,1801),BANDS])
    rows, sens = [], []
    for cap,key in product(CAPS,("b10","b5","b3","u10")):
        bounds = DAC_RANGES[key][:2]
        ref, dac = calibrated_spectra(f,key)
        h = matrix(cap,f)
        opa_terms = []
        for ch,part in zip(CHANNELS,REFS):
            raw = p2_csv(f"D_noise_{cap if ch!='BIAS' else 0}nF_{part}")
            opa_terms.append(np.exp(np.interp(np.log(f),np.log(raw.Hz),
                                              2*np.log(raw.density_V_sqrtHz))))
        opa = np.stack(opa_terms,axis=1)
        selected_codes = ("zero","X1","XeqZ5","Z10_X1") if key=="b10" else ("zero","X1")
        for code in selected_codes:
            fixed = code_to_voltage(np.array(CODES[code]),key)
            for name,weights in MODES.items():
                weight = np.array(weights)
                path = weight@h
                ref_gain = path@(fixed/VREF)
                pref = abs(ref_gain)**2*ref
                pdac = np.sum(abs(path)**2,axis=1)*dac
                popa = opa@(weight**2)
                total = pref+pdac+popa
                if cap==10 and key=="b10" and name in ("X-Z","-Z-X","Xdiff","Zcm_X","BIAS"):
                    write_csv(f"piezo_noise_spectrum_{code}_{name}","analytical",
                              ("Hz","ADR_V_sqrtHz","DAC_V_sqrtHz","OPA_V_sqrtHz","total_V_sqrtHz"),
                              zip(f,np.sqrt(pref),np.sqrt(pdac),np.sqrt(popa),np.sqrt(total)))
                dc_coeff = np.real(ref_gain[0])
                sens.append({"range":key,"cap_nF":cap,"code_case":code,"projection":name,
                             "X_code_V":float(fixed[0]),"Y_code_V":float(fixed[1]),"Z_code_V":float(fixed[2]),
                             "sample_code_V":float(fixed[3]),"common_Vref_gain_near_DC_V_per_V":float(dc_coeff),
                             "common_Vref_gain_20kHz_V_per_V":float(np.interp(2e4,f,abs(ref_gain)))})
                span = bounds[1]-bounds[0]
                # Combine nominal code spans with the 13-V electrode envelope on
                # individual electrodes. Dedicated Xdiff full span is twice one DAC.
                projection_V_peak = span/2
                if name.endswith("diff"):
                    projection_V_peak *= 2
                for band in BANDS:
                    components = [float(np.sqrt(integrate(f,p,.1,band))) for p in (pref,pdac,popa,total)]
                    r,d,o,v = components
                    dr = float(20*np.log10(projection_V_peak/(np.sqrt(2)*v)))
                    rows.append({"range":key,"cap_nF":cap,"code_case":code,"projection":name,
                                 "f_low_Hz":.1,"f_high_Hz":band,"ADR_rms_V":r,"DAC_proxy_rms_V":d,
                                 "real_spice_OPA_rms_V":o,"total_rms_V":v,"total_6p6sigma_pp_V":6.6*v,
                                 "DAC_plus_OPA_without_shared_reference_scenario_rms_V":float(np.hypot(d,o)),
                                 "reference_sine_peak_V":projection_V_peak,
                                 "dynamic_range_dB":dr,"noise_limited_bits":(dr-1.76)/6.02})
    write_rows("piezo_noise_budget","analytical",rows)
    write_rows("piezo_shared_reference_coefficients","analytical",sens)
    return rows,sens


def analyze_crosstalk():
    table = p2_csv("D_tolerance_samples")
    bycase = {(case,axis):part.sort_values("Hz") for (case,axis),part in table.groupby(["case","axis"])}
    tone_rows, raster_rows = [], []
    for (case,axis), part in bycase.items():
        freq = part.Hz.to_numpy()
        a = part.XY_to_CM_real.to_numpy()+1j*part.XY_to_CM_imag.to_numpy()
        b = part.Z_to_DM_real.to_numpy()+1j*part.Z_to_DM_imag.to_numpy()
        desired = part.XY_to_DM_V_per_V.to_numpy()
        direct_z = part.Z_to_CM_V_per_V.to_numpy()

        def interp(v, query):
            freq_log = np.log(freq)
            return np.interp(np.log(query),freq_log,v.real)+1j*np.interp(np.log(query),freq_log,v.imag)

        for hz in (1,10,50,100,1000,5000,10000,20000):
            ax,bx = interp(a,hz),interp(b,hz)
            tone_rows.append({"case":case,"axis":axis,"scan_Hz":hz,"apparent_Z_V_per_command_V":abs(ax),
                              "Z_to_XY_normalized_V_per_V":abs(bx),
                              "XY_CM_rejection_dB":20*np.log10(abs(interp(desired,hz))/max(abs(ax),1e-20)),
                              "Z_DM_rejection_dB":20*np.log10(abs(interp(direct_z,hz))/max(abs(bx),1e-20)),
                              "apparent_Z_complex_phase_deg":float(np.angle(-ax,deg=True))})
        for hz in (1,10,50,100):
            odd = np.arange(1,1+20000//hz,2)
            harmonic_amplitude = 8/(np.pi**2*odd**2)
            leak = np.linalg.norm(harmonic_amplitude*interp(a,hz*odd))/np.sqrt(2)
            raster_rows.append({"case":case,"axis":axis,"scan_Hz":hz,"XY_triangle_peak_V":1,
                                "apparent_Z_electrical_RMS_V":float(leak),
                                "upper_harmonic_Hz":int(hz*odd[-1])})
    write_rows("piezo_crosstalk_tone","analytical",tone_rows)
    write_rows("piezo_crosstalk_raster","analytical",raster_rows)
    stats = []
    for hz in (1,10,50,100):
        mc = [r["apparent_Z_electrical_RMS_V"] for r in raster_rows
              if r["scan_Hz"]==hz and r["case"].startswith("mc_")]
        cap = [r["apparent_Z_electrical_RMS_V"] for r in raster_rows
               if r["scan_Hz"]==hz and r["case"].startswith("Cdiff")]
        stats.append({"scan_Hz":hz,"MC_p95_apparent_Z_rms_V":float(np.quantile(mc,.95)),
                      "capacitors_only_max_apparent_Z_rms_V":max(cap)})
    write_rows("piezo_crosstalk_raster_summary","analytical",stats)
    return stats


def clipped_scans():
    ranges = p2_json("D_piezo_bias")["dc"]["ranges_by_DAC_full_scale_V"]["10"]
    hz = 50
    t,fs = sample_grid(hz)
    f = rfftfreq(len(t),1/fs)
    sine = np.sin(2*np.pi*hz*t)
    rows = []
    for xpk,z,cap in product((3,5,8,10),(0,5,10),CAPS):
        dx = code_to_voltage(xpk*sine,"b10")
        dz = np.full(len(t),code_to_voltage(z,"b10"))
        xf,zf = rfft(dx),rfft(dz)
        branches, unconstrained, degrees = [], [], []
        for ch in CHANNELS[:2]:
            terminal = xf*response(cap,f,"x",ch) + zf*response(cap,f,"z",ch)
            cap_deembed = 1+2j*np.pi*f*220*cap*1e-9
            core = irfft(terminal*cap_deembed,n=len(t))
            limits = ranges[ch]["min_V"],ranges[ch]["max_V"]
            clipped = np.clip(core,*limits)
            branches.append(irfft(rfft(clipped)/cap_deembed,n=len(t)))
            unconstrained.append(irfft(terminal,n=len(t)))
            degrees.append(float(np.mean(clipped!=core)))
        diff = branches[0]-branches[1]
        clean = unconstrained[0]-unconstrained[1]
        result,_ = tone_metrics(diff,fs,hz)
        expected,_ = tone_metrics(clean,fs,hz)
        rows.append({"X_peak_V":xpk,"Z_DC_V":z,"cap_nF":cap,"scan_Hz":hz,
                     "headroom_using_13V_V":13-(xpk+z),"clip_fraction_electrode_plus":degrees[0],
                     "clip_fraction_electrode_minus":degrees[1],"diff_gain_clipped_relative":result["amplitude_V_peak"]/expected["amplitude_V_peak"],
                     "diff_THD_clipped_dBc":result["thd_dBc"],"diff_THD_linear_with_DAC_codes_dBc":expected["thd_dBc"]})
        if xpk==8 and z==10 and cap==10:
            write_csv("piezo_clipping_example","behavioral_sim",
                      ("time_s","ideal_diff_V","clipped_diff_V","electrode_plus_V","electrode_minus_V"),
                      zip(t[::16],clean[::16],diff[::16],branches[0][::16],branches[1][::16]))
    write_rows("piezo_clipping_metrics","behavioral_sim",rows)
    return rows


def dc_loading_sensitivity():
    # X/Y each see divider 6k and summer 3k. Z drives four 3k input arms;
    # the difference amplifier summing nodes sit at X/2 and Y/2 at DC.
    load_y = np.array([[1/2000,0,0,0],[0,1/2000,0,0],
                       [-1/6000,-1/6000,4/3000,0],[0,0,0,1/3000]])
    rows = []
    for name,volts in {"X1":CODES["X1"],"Z10_X1":CODES["Z10_X1"],
                       "fullscale_equal":(10,10,10,10),"Z10_Xm10_Ym10":(-10,-10,10,0)}.items():
        commands = np.array(volts,dtype=float)
        loaded = np.linalg.solve(np.eye(4)+.5*load_y,commands)
        for axis,nom,v,i in zip(AXES,commands,loaded,load_y@loaded):
            rows.append({"case":name,"axis":axis,"command_V":nom,"output_V":v,
                         "deviation_V":v-nom,"DAC_load_current_A":i})
    write_rows("piezo_DAC_DC_loading_sensitivity","analytical",rows)
    return rows



def spatial(budgets,raster):
    rows, coupling = [], []
    stats = {r["scan_Hz"]:r for r in raster}
    for record in budgets:
        if record["code_case"]!="X1" or record["cap_nF"]!=10:
            continue
        name,key = record["projection"],record["range"]
        if name=="BIAS":
            for cond in (1e-9,10e-9,100e-9):
                coupling.append({"range":key,"band_Hz":record["f_high_Hz"],"conductance_S":cond,
                                 "input_voltage_noise_V_rms":record["total_rms_V"],
                                 "tunnel_current_rms_A":record["total_rms_V"]*cond})
            continue
        span = DAC_RANGES[key][1]-DAC_RANGES[key][0]
        q = span/LEVELS
        factor = .5 if name.endswith("diff") else 1.
        for slope in (2,10,50):
            delta = q*slope*1e3
            sigma = record["total_rms_V"]*factor*slope*1e3
            rows.append({"range":key,"band_Hz":record["f_high_Hz"],"projection":name,
                         "sensitivity_nm_per_normalized_command_V":slope,"DAC_step_pm":delta,
                         "displacement_rms_pm":sigma,"ten_pm_to_step_margin":10/delta,
                         "ten_pm_to_noise_margin":10/sigma,
                         "pseudo_Z_from_1V_XY_triangle_50Hz_MC_p95_pm":stats[50]["MC_p95_apparent_Z_rms_V"]*slope*1e3,
                         "pseudo_Z_from_1V_XY_triangle_50Hz_caps_only_pm":stats[50]["capacitors_only_max_apparent_Z_rms_V"]*slope*1e3})
    write_rows("piezo_spatial_mapping","analytical",rows)
    write_rows("piezo_bias_current_coupling","analytical",coupling)
    return rows,coupling


def main():
    ranges = dac_table()
    stairs = staircases()
    impulses = glitches()
    tracking,steps = dynamic()
    raster = analyze_crosstalk()
    clips = clipped_scans()
    b,s = budget()
    coord,coupling = spatial(b,raster)
    dac_loading = dc_loading_sensitivity()
    write_json("piezo_clarity","behavioral_sim",{
        "phase2_sources":{"transfer":"D_ac_{cap}nF_{axis}.csv","noise":"D_noise_{cap}nF_{core}.csv",
                          "tolerance":"D_tolerance_samples.csv","limiting_DC":"D_piezo_bias.json",
                          "method_type":"real_spice"},
        "staircase_scenario":"One-volt peak triangle, zero-centered for bipolar, 1 V DC for unipolar. Quantizer and zero-order hold; illustrative first-order DAC settling inferred from 5 us/512 LSB. Phase 2 files treat ideal DAC drive; local DAC 0.5-ohm DC output impedance spec is documented, not extrapolated as a broadband pole.",
        "glitch_scenario":"Isolated positive rectangular equivalent preserving datasheet area and peak, applied at one major carry, impulse propagated by SPICE frequency response. Polarity and shape on the board are unknown.",
        "clipping_scenario":"Estimated unladen op amp clamp from Phase 2, board output capacitor pole removed before limiter and restored after limiter. Output limit at 13 V is an electrical envelope, not a loaded per-unit guarantee.",
        "dynamic_scenario":"Nominal closed-loop electrical transfer with 1/10/100 nF assumed load and ideal rails; periodic filtering, group delay phase corrected at the line fundamental. Quantized 1 V sine THD is model output (DAC rounding plus linear board); no measured code table or piezo mechanics.",
        "raw_staircase_cases":len(stairs),"glitch_cases":len(impulses),
        "tracking_cases":len(tracking),"Z_and_bias_steps":steps,"clipping":clips,
        "related_analytical_results":"piezo_analytical.json",
    })
    write_json("piezo_analytical","analytical",{
        "ranges":ranges,"noise_bands_Hz":[.1,*BANDS],"noise_budget_rows":len(b),
        "budget_files":["piezo_noise_budget.csv","piezo_shared_reference_coefficients.csv"],
        "reference_equation":"AD5761R Vout(D) = Vref × (m D / 65536 − c), so at fixed D, g_i = V_i/Vref. For shared noise and arbitrary output projection w, PSD = |w^T H g|^2 S_ref. Sum complex paths before squaring. ±10V m=8/c=4, full-span gain 8 and DC excursion sensitivity ±4, midscale sensitivity 0.",
        "reference_examples":[r for r in s if r["range"]=="b10" and r["cap_nF"]==10
                              and r["projection"] in ("X-Z","-Z-X","Xdiff","Zcm_X","BIAS")],
        "PSD_assumptions":"ADR fit uses 80 nV/√Hz at 1 kHz and 1.75 µVpp 0.1–10 Hz converted by 6.6. DAC proxy fits each external-reference 10 kHz and 100 kHz figure and applies the shared low-band row as a shape scenario. That spec includes the test reference of unknown spectrum; adding board shared ADR may double-count that part. DAC-only + OPA is included as comparison, not an asserted lower bound. No cross-core rail correlation measured; separate DAC and OPA devices use independent terms after modeling shared reference.",
        "DR":"reference full-scale sinusoidal RMS divided by output noise; noise-equivalent bits (DR−1.76)/6.02 do not represent code INL, drift, effective DAC bit depth or usable headroom under stacked axes.",
        "crosstalk":"Phase 2 samples interpolated in complex response on log-frequency. Triangle harmonic projection through 20 kHz; pseudo Z is electrical, -half sum. 100 run P95 is across X and Y, independent uniform 0.5% R and 5% C from Phase 2.",
        "raster_crosstalk":raster,"spatial_note":"All 2/10/50 nm/V are sensitivity scenarios on normalized Xdiff/2 or Ydiff/2, Zcm, or individual drive. A physical calibration in nm per full difference instead would change the factor. Baseline uses electrode model 10 nF.",
        "spatial_examples":[r for r in coord if r["range"]=="b10" and r["band_Hz"]==1000
                            and r["projection"] in ("Xdiff","Zcm_X")],
        "bias_coupling":coupling,
        "DAC_DC_output_loading":dac_loading,
        "loading_note":"Ideal DC board summing/divider nodes with datasheet typical unloaded DAC Rout=0.5 ohm, kept out of broadband FFT. Nominal DAC load minimum 1 kohm for ±10 V; ideal small-signal Z at X=Y=0 sees 750 ohm and is outside that characterization load.",
    })


if __name__ == "__main__":
    main()
