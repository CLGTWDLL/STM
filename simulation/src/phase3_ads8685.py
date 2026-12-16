"""ADS8685 quantization, folding, dither, and decimation with Phase 2 TIA data."""
from dataclasses import dataclass

import numpy as np
from scipy.optimize import root
from scipy.special import ndtr

from phase3_common import (
    complex_response, integrate, p2_csv, record_sources, tone_metrics,
    write_csv, write_json, write_rows,
)

TIA_AC = "A_cable_50pF_ac"
TIA_NOISE = "A_cable_50pF_noise"
SEED = 868501
RATE = (500_000, 100_000, 10_000)
BASE_RATE = 2_500_000
BAND = (1, 1_000_000)
FS_REF = 4.096
BITS = 16
LEVELS = 2**BITS
OSR = (1, 16, 64, 256, 512, 1024, 786, 2500, 25000)
A, B = np.linalg.solve([[1,1],[(1/6)**2,(1/6)**4]], 10**(np.array([3,.1])/10)-1)


@dataclass(frozen=True)
class AdcRange:
    register: int
    multiple: float
    bipolar: bool
    rin_Mohm: float
    input_bias_node_V: float
    snr_min_dB: float
    snr_typ_dB: float
    sinad_min_dB: float
    hist_mean: float
    hist_sigma_codes: float

    @property
    def key(self):
        return f"0x{self.register:X}"

    @property
    def hi(self):
        return self.multiple*FS_REF

    @property
    def lo(self):
        return -self.hi if self.bipolar else 0.

    @property
    def q(self):
        return (self.hi-self.lo)/LEVELS


RANGES = (
    AdcRange(0,3,True,1.2,2.5,90.5,92,90.4,32768.24,.57),
    AdcRange(1,2.5,True,1,2.2,90.5,92,90.4,32767.24,.56),
    AdcRange(2,1.5,True,1.2,2.0,89.5,91.5,89.4,32768.21,.62),
    AdcRange(3,1.25,True,1,2.0,89.5,91.5,89.4,32768.11,.62),
    AdcRange(4,.625,True,1,1.6,87.75,90,87.65,32768.22,.75),
    AdcRange(8,3,False,1.2,2.6,89.25,91,89,32767.73,.60),
    AdcRange(9,2.5,False,1,2.5,89,91,88.75,32768.41,.62),
    AdcRange(10,1.5,False,1.2,2.7,88,90,87.75,32768.42,.76),
    AdcRange(11,1.25,False,1,2.5,87.5,90,87.25,32768.32,.78),
)


def lpf(f):
    x = f/15e3
    # H = 1/(1 + j*x*sqrt(a+2*sqrt(b)) - x^2*sqrt(b)).
    return 1/(1+1j*x*np.sqrt(A+2*np.sqrt(B))-x*x*np.sqrt(B))


def noise_data(stem=TIA_NOISE):
    data = p2_csv(stem)
    return data.Hz.to_numpy(), data.output_V_sqrtHz.to_numpy()**2


def tia(f):
    return complex_response(p2_csv(TIA_AC), f, "Zt_output_real_ohm", "Zt_output_imag_ohm")


def source_psd(f,stem=TIA_NOISE):
    ft, power = noise_data(stem)
    return np.interp(f, ft, power, left=0., right=0.)


def hist_sigma(spec):
    """Fit pre-quantizer Gaussian mean and sigma to both published code moments."""
    k = np.arange(-9, 10)
    target = spec.hist_mean-np.floor(spec.hist_mean)

    def error(params):
        center, width = params[0], np.exp(params[1])
        p = np.diff(ndtr((np.r_[k-.5, k[-1]+.5]-center)/width))
        m = p@k
        return m-target, p@(k-m)**2-spec.hist_sigma_codes**2

    fit = root(error, [target, np.log(.55)])
    if not fit.success or max(abs(np.array(error(fit.x))))>1e-8:
        raise ValueError(f"ADC histogram fit failed for {spec.key}")
    return float(np.exp(fit.x[1]))*spec.q


def parameter_table():
    rows = []
    for s in RANGES:
        rows.append({
            "range":s.key,"low_V":s.lo,"high_V":s.hi,"Rin_typ_Mohm":s.rin_Mohm,
            "Rin_min_Mohm":s.rin_Mohm*.85,"Rin_max_Mohm":s.rin_Mohm*1.15,
            "input_current_intercept_V":s.input_bias_node_V,
            "SNR_min_dB":s.snr_min_dB,"SNR_typ_dB":s.snr_typ_dB,
            "SINAD_min_dB":s.sinad_min_dB,"SINAD_typ_dB":s.snr_typ_dB,
            "ENOB_from_typ_SINAD":(s.snr_typ_dB-1.76)/6.02,"THD_typ_dBc":-112,"SFDR_typ_dBc":114,
            "offset_typ_abs_mV":.2,"offset_max_abs_mV":1 if s.bipolar else 2,
            "histogram_mean_codes":s.hist_mean,"histogram_sigma_LSB":s.hist_sigma_codes,
            "histogram_input_referred_code_rms_V":s.hist_sigma_codes*s.q,
        })
    write_rows("adc_datasheet_ranges","analytical",rows)
    write_json("ads8685_datasheet","analytical",{
        "model":"ADS8685IPWR, PW/TSSOP-16","source_checksums":record_sources(
            "tmp/pdfs/ads8681.txt","Reference/ads8681.pdf"),
        "source":"TI ZHCSEV3E / SBAS633E, §6.5 pp.5–8 and §7.3.5, Table 7-3, Fig.6-13–6-21",
        "resolution_bits":16,"max_sample_Hz":500000,"conversion_ns_max":1000,"acquisition_ns_min_at_max_rate":1000,
        "Vref_internal_V":{"min":4.095,"typ":FS_REF,"max":4.097},
        "AFE":{"order":2,"measured_typ_minus3dB_Hz":15000,"typ_minus0p1dB_Hz":2500,
               "fitted_natural_frequency_Hz":15000/B**.25,"fitted_Q":1/np.sqrt(2+A/np.sqrt(B)),
               "note":"unity-DC all-pole fit through the two datasheet magnitude points; curves 7-5/7-6 are typical; pole values are derived, not guaranteed"},
        "INL_endpoint_abs_LSB":{"typ":.5,"max":1.2},"DNL_abs_LSB":{"typ":.4,"max":.7},
        "DC_histogram_note":"Printed sigma in output codes at midscale, shared-family typical figures with no individual model identification; no separately guaranteed pre-quantizer transition RMS.",
        "dynamic_test":"1 kHz, -0.25 dBFS source, max rate, dB values referenced to FSR; THD first nine harmonics",
        "ranges":rows,
    })


def fold(fs, use_lpf,stem=TIA_NOISE):
    ft, power = noise_data(stem)
    analog = power*(abs(lpf(ft))**2 if use_lpf else 1)
    total = integrate(ft, analog, *BAND)
    inband = integrate(ft, analog, BAND[0],fs/2)
    x = np.unique(np.r_[0,np.geomspace(.025,fs/2,4201),np.linspace(0,fs/2,4001)])
    gain = (lambda f: abs(lpf(f))**2) if use_lpf else (lambda f: 1.)
    main = source_psd(x,stem)*gain(x)
    aliases = np.zeros_like(x)
    for harmonic in range(1,1+int(np.ceil(BAND[-1]/fs))):
        for sign in (-1,1):
            f = harmonic*fs + sign*x
            aliases += source_psd(f,stem)*gain(f)
    reconstructed = float(np.trapezoid(main+aliases,x))
    if abs(reconstructed/total-1)>.002:
        raise ValueError(f"PSD folding did not conserve power: {fs}, {reconstructed/total:g}")
    return x,main,aliases,inband,total


def folding(rms_data):
    rows = []
    for fs in RATE:
        for enabled in (False,True):
            x,main,alias,inband,total = fold(fs,enabled)
            name = "AFE" if enabled else "direct"
            write_csv(f"adc_fold_{fs}_{name}","analytical",
                      ("baseband_Hz","native_V2_per_Hz","aliased_V2_per_Hz","total_V2_per_Hz"),
                      zip(x,main,alias,main+alias))
            for r in RANGES:
                adc = rms_data[r.key]["adc_dc_code_rms_V"]
                rows.append({"range":r.key,"sample_Hz":fs,"path":name,"inband_variance_V2":inband,
                             "alias_variance_V2":total-inband,"alias_fraction":(total-inband)/total,
                             "TIA_sampled_rms_V":float(np.sqrt(total)),
                             "ADC_total_from_histogram_V":adc,"total_sample_rms_V":float(np.hypot(np.sqrt(total),adc))})
    write_rows("adc_alias_summary","analytical",rows)
    return rows


def phase2_alias_bridge():
    rows = []
    for stem in ("A_open_noise",TIA_NOISE):
        for fs in RATE:
            _,_,_,i0,t0 = fold(fs,False,stem)
            _,_,_,i1,t1 = fold(fs,True,stem)
            rows.append({"TIA_source":stem,"sample_Hz":fs,"direct_alias_fraction":(t0-i0)/t0,
                         "AFE_alias_fraction":(t1-i1)/t1,"direct_alias_variance_V2":t0-i0,
                         "AFE_alias_variance_V2":t1-i1,"alias_suppression_dB":10*np.log10((t0-i0)/(t1-i1)),
                         "AFE_total_variance_reduction_dB":10*np.log10(t0/t1)})
    write_rows("adc_alias_phase2_bridge","analytical",rows)
    return rows


def resolution():
    f,p = noise_data()
    filtered = p*abs(lpf(f))**2
    reference_rms = {
        "TIA_1_318Hz_rms_V":float(np.sqrt(integrate(f,p,1,318))),
        "TIA_1_15kHz_rms_V":float(np.sqrt(integrate(f,p,1,15000))),
        "TIA_1_1MHz_rms_V":float(np.sqrt(integrate(f,p,*BAND))),
        "TIA_AFE_1_1MHz_rms_V":float(np.sqrt(integrate(f,filtered,*BAND))),
    }
    rows = {}
    gain = float(abs(tia(0.)))
    for r in RANGES:
        sigma = hist_sigma(r)
        adc_snr = (r.hi-r.lo)/(2*np.sqrt(2))*10**(-r.snr_typ_dB/20)
        # R2+R23 sees I=(Vin-Vinternal)/Rin. Phase 2 AC loading used a 1-Mohm
        # linear shunt with zero intercept for all plots; use nominal range-specific
        # R and intercept for this independent DC boundary correction.
        shift = r.input_bias_node_V*(220+.470)/(r.rin_Mohm*1e6+220+.470)
        rows[r.key] = {"range":r.key,"low_V":r.lo,"high_V":r.hi,"lsb_V":r.q,"lsb_input_A":r.q/gain,
                       "quant_uniform_rms_V":r.q/np.sqrt(12),
                       "adc_dc_code_rms_V":r.hist_sigma_codes*r.q,
                       "adc_total_from_1kHz_SNR_rms_V":adc_snr,
                       "adc_prequant_sigma_hist_fit_V":sigma,
                       "adc_prequant_sigma_SNR_subtract_uniform_V":float(np.sqrt(adc_snr**2-r.q**2/12)),
                       "prequant_combined_sigma_over_LSB":float(np.hypot(sigma,reference_rms["TIA_AFE_1_1MHz_rms_V"])/r.q),
                       "range_specific_input_IV_offset_at_zero_core_V":shift,
                       "range_specific_external_load_DC_ratio":1/(1+(220+.470)/(r.rin_Mohm*1e6)),
                       "adc_to_TIA_318Hz_raw_rms_ratio":r.hist_sigma_codes*r.q/reference_rms["TIA_1_318Hz_rms_V"],
                       **reference_rms}
    write_rows("adc_resolution_ranges","analytical",list(rows.values()))
    return rows


def quant(v,spec,inl=False,dnl=False):
    u = (v-spec.lo)/spec.q
    if inl:
        # End-point-zero 1.2-LSB sensitivity perturbation. Adjacent transitions
        # remain monotonic; a manufactured INL/DNL profile is not assumed.
        u = u + 1.2*np.sin(2*np.pi*u/LEVELS)
    rounded = np.floor(u)
    if dnl:
        lower = rounded+np.where((rounded % 2)==0,.2,-.2)
        upper = rounded+1+np.where((rounded % 2)==0,-.2,.2)
        lower = np.where((rounded<=0)|(rounded>=LEVELS),rounded,lower)
        upper = np.where((rounded<0)|(rounded>=LEVELS-1),rounded+1,upper)
        rounded = rounded + (u>=upper).astype(float) - (u<lower).astype(float)
    return spec.lo+(np.clip(rounded,0,LEVELS-1)+.5)*spec.q,(rounded<0)|(rounded>=LEVELS)


def analog_record(rng, filtered=True):
    n = BASE_RATE
    f = np.fft.rfftfreq(n,1/BASE_RATE)
    amplitude = np.sqrt(source_psd(f)*BASE_RATE*n/4)
    coeff = (rng.standard_normal(len(f))+1j*rng.standard_normal(len(f)))*amplitude
    if filtered:
        coeff *= lpf(f)
    coeff[[0,-1]] = 0
    return np.fft.irfft(coeff,n)


def local_dc(r, input_current):
    real_offset = float(p2_csv("A_dc_adc_requested_points").query("abs(tunnel_current_A) < 1e-18").terminal_V.iloc[0])
    core = real_offset+float(np.real(tia(0.)))*input_current
    return core+r.input_bias_node_V*(220+.470)/(r.rin_Mohm*1e6+220+.470)


def simulated_adc(rows,analog):
    rng = np.random.default_rng(SEED+1)
    summaries = []
    for rate in RATE:
        t = np.arange(rate)/rate
        tia_n = analog[::BASE_RATE//rate]
        for r in RANGES:
            sigma = rows[r.key]["adc_prequant_sigma_hist_fit_V"]
            n = tia_n+rng.standard_normal(len(t))*sigma
            modes = ((1e-9,"positive_tunnel_current"),) if r.bipolar else (
                (1e-9,"positive_incompatible"),(-1e-9,"reversed_current_scenario"))
            for dc,label in modes:
                v0 = local_dc(r,dc)
                for current in (10e-12,100e-12):
                    f0 = 50
                    h = tia(f0)*lpf(f0)
                    signal = np.real(current*h*np.exp(2j*np.pi*f0*t))
                    v,clip = quant(v0+signal+n,r)
                    stats, power = tone_metrics(v,rate,f0)
                    backoff = 20*np.log10((r.hi-r.lo)/(2*current*abs(h)))
                    model_sigma = np.hypot(rows[r.key]["TIA_AFE_1_1MHz_rms_V"], rows[r.key]["adc_dc_code_rms_V"])
                    clipped = float(np.mean(clip))
                    result = {"range":r.key,"sample_Hz":rate,"bias_case":label,"tone_Hz":f0,
                              "input_bias_A":dc,"input_tone_peak_A":current,"input_DC_V":v0,
                              "clipped_fraction":clipped,"phase_deg":float(np.angle(h,deg=True)),
                              "delta_I_min_fullband_rms_A":float(model_sigma/abs(h)) if clipped==0 else None,
                              **stats, "test_tone_ENOB_equiv":(stats["sinad_dB"]-1.76)/6.02 if stats["sinad_dB"] is not None else None,
                              "FS_referred_ENOB_estimate":(stats["sinad_dB"]+backoff-1.76)/6.02 if stats["sinad_dB"] is not None else None}
                    if r.register in (0,4) and current==10e-12 and r.bipolar:
                        suffix = f"{r.register}_{rate}"
                        f = np.fft.rfftfreq(len(t),1/rate)
                        select = np.r_[np.arange(min(4000,len(f))),np.arange(4000,len(f),max(1,len(f)//4500))]
                        write_csv(f"adc_fft_{suffix}","behavioral_sim",("Hz","bin_power_V2"),zip(f[select],power[select]))
                        window = t<.043
                        stride = max(1,int(rate/12000))
                        indexes = np.flatnonzero(window)[::stride]
                        write_csv(f"adc_trace_{suffix}","behavioral_sim",("time_s","filtered_signal_ac_V","output_ac_V"),
                                  zip(t[indexes],signal[indexes],v[indexes]-np.mean(v)))
                        warped,_ = quant(v0+signal+n,r,True)
                        result["INL_sensitivity_SINAD_dB"] = tone_metrics(warped,rate,f0)[0]["sinad_dB"]
                        nonuniform,_ = quant(v0+signal+n,r,dnl=True)
                        result["DNL_sensitivity_SINAD_dB"] = tone_metrics(nonuniform,rate,f0)[0]["sinad_dB"]
                    summaries.append(result)
    write_rows("adc_tone_metrics","behavioral_sim",summaries)
    return summaries


def decimation(rows, analog):
    rng = np.random.default_rng(SEED+2)
    fs = RATE[0]
    analog = analog[::BASE_RATE//fs]
    f = np.arange(1,BAND[-1]+1,dtype=float)
    psd = source_psd(f)*abs(lpf(f))**2
    delta = np.rint(f/fs)
    wrap = f/fs-delta
    # Periodic discrete boxcar transfer evaluated on analog noise frequencies.
    analog_rms = {m:float(np.sqrt(np.trapezoid(psd*(np.sinc(m*wrap)/np.sinc(wrap))**2,f))) for m in OSR}
    analytic, measured = [], []
    for r in RANGES:
        data = rows[r.key]
        noise = rng.standard_normal(len(analog))*data["adc_prequant_sigma_hist_fit_V"]
        backoff = (r.hi-r.lo)/(2*np.sqrt(2))
        for m in OSR:
            adc = data["adc_dc_code_rms_V"]/np.sqrt(m)
            tia_n = analog_rms[m]
            total = float(np.hypot(tia_n,adc))
            analytical = {"range":r.key,"OSR":m,"equivalent_BW_Hz":fs/(2*m),
                          "TIA_output_rms_V":tia_n,"ADC_output_rms_V":adc,"total_V_rms":total,
                          "ADC_below_TIA":bool(adc<tia_n),"adc_to_TIA_rms_ratio":adc/tia_n,
                          "delta_I_min_A":total/abs(float(np.real(tia(0.)))),
                          "electrical_noise_ENOB":(20*np.log10(backoff/total)-1.76)/6.02}
            analytic.append(analytical)
            for phase in (0.,.25,.49):
                setpoint = r.lo+(LEVELS/2+phase)*r.q
                v,_ = quant(setpoint+analog+noise,r)
                average = v[:len(v)//m*m].reshape(-1,m).mean(axis=1)
                measured.append({"range":r.key,"OSR":m,"equivalent_BW_Hz":fs/(2*m),
                                 "fractional_threshold_phase_LSB":phase,"groups":len(average),
                                 "ADC_input_dither_over_LSB":data["prequant_combined_sigma_over_LSB"],
                                 "code_mean_error_V":float(np.mean(average)-setpoint),
                                 "quantized_output_rms_V":float(np.std(average,ddof=1)),
                                 "ideal_analog_rms_V":tia_n})
    write_rows("adc_OSR_analytical","analytical",analytic)
    write_rows("adc_OSR_trials","behavioral_sim",measured)
    return analytic,measured


def main():
    parameter_table()
    rows = resolution()
    alias = folding(rows)
    reference_bridge = phase2_alias_bridge()
    analog = analog_record(np.random.default_rng(SEED))
    tones = simulated_adc(rows,analog)
    osr, trials = decimation(rows,analog)
    bands = [row for row in osr if row["OSR"] in (786,2500,25000)]
    write_json("ads8685_analysis","behavioral_sim",{
        "TIA_source":{"input_frequency_response":TIA_AC,"input_PSD":TIA_NOISE,
                      "simulation_method":"real_spice","path":"candidate 50 pF cable + board R23/C65 + Phase 2 1 Mohm; range-specific I-V intercept correction to DC only"},
        "seed":SEED,"input_noise_grid_analog_Hz":BASE_RATE,"record_s":1,
        "ADC_noise_model":"Gaussian sigma fitted to printed histogram mean and code sigma; range-specific sine SNR used as independent estimate only. No second addition of histogram or uniform quantization noise in the code simulation.",
        "transition_sensitivities":"independent synthetic INL smooth endpoint-zero 1.2 LSB and interior alternating DNL ±0.4 LSB perturbations. Actual code thresholds remain unknown; baseline uses ideal 16-bit thresholds.",
        "sampling":"ideal conversion clock, no jitter or protocol model; full input PSD from 1 Hz to 1 MHz, no extrapolation outside",
        "signal":"50 Hz coherent sine at 10 or 100 pA peak. Negative bias alternative illustrates valid unipolar use; positive 1 nA clips on every unipolar range.",
        "scope":"SNR, SINAD, SFDR are for the weak tone. Full-scale-referred ENOB adds backoff at that code operating point, whereas OSR effective bits use electrical noise floor and omit systematic errors.",
        "resolution_table":"adc_resolution_ranges.csv","alias_table":"adc_alias_summary.csv",
        "blocking_points":[entry for entry in tones if entry["clipped_fraction"]>0],
        "tone_metrics":tones,"osr_trial_count":len(trials),
        "analytical_companion":"ads8685_analytical.json",
    })
    write_json("ads8685_analytical","analytical",{
        "resolution":list(rows.values()),"alias":alias,"Phase2_38p9pct_open_to_loaded_bridge":reference_bridge,"averaging_targets":bands,
        "prequant_sigma_rule":"0.5 LSB is a rule of thumb. Published DC code sigma already contains quantization; histogram fit inverts quantization.",
        "decimation":"500 kSPS rectangular average with ENBW=fs/(2M); colored TIA power integrated with boxcar response and white ADC code noise budget scaled by sqrt(M). Quantizer residual bias, correlation and systematic ADC errors are outside the power-only comparison.",
        "delta_I_min":"SNR=1 quasi-static equivalent output RMS divided by 50 pF case DC transimpedance; current estimate below one code requires averaging/dither",
    })


if __name__ == "__main__":
    main()
