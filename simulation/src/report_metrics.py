"""Define the published numbers, their source selectors, and display units."""
import csv
from dataclasses import dataclass
from decimal import Decimal
from functools import cache
import json

from config import DATA


@cache
def load(name):
    with (DATA / name).open(encoding="utf-8", newline="") as file:
        if name.endswith(".csv"):
            return list(csv.DictReader(file))
        return json.load(file, parse_float=Decimal)


@dataclass(frozen=True)
class Metric:
    value: Decimal
    digits: int
    source: str

    @property
    def display(self):
        return f"{self.value:,.{self.digits}f}".replace("-", "−")


def select(rows, **fields):
    matches = [row for row in rows if all(str(row[k]) == str(v) for k, v in fields.items())]
    if len(matches) != 1:
        raise ValueError(f"Expected one source row for {fields}, got {len(matches)}")
    return matches[0]


def metrics():
    result = {}

    def put(key, value, digits, source, scale=1):
        if key in result:
            raise ValueError(f"Duplicate metric {key}")
        result[key] = Metric(Decimal(str(value)) * Decimal(str(scale)), digits, source)

    def bind(file, root=()):
        def add(key, path, digits=0, scale=1):
            row = load(file)
            for part in (*root, *path):
                row = row[part]
            return put(key, row, digits, f"data/{file}#{'/'.join(map(str, (*root, *path)))}", scale)
        return add

    def row_metrics(file, row, prefix, columns, selector):
        for suffix, column, digits, scale in columns:
            put(f"{prefix}_{suffix}", row[column], digits, f"data/{file}#{selector}/{column}", scale)

    def csv_row(file, prefix, columns, **fields):
        row_metrics(file, select(load(file), **fields), prefix, columns, repr(fields))

    truth_file = "circuit_truth.json"
    truth = load(truth_file)
    total = 0
    for board in ("PreAmp", "Controller"):
        checked = truth["boards"][board]["crosscheck"]
        pins = checked["pcb_named_net_matches"] + checked["pcb_anonymous_net_matches"]
        put(board.lower() + "_pins", pins, 0, f"data/{truth_file}#boards/{board}/crosscheck")
        put(board.lower() + "_parts", checked["designator_count"], 0, f"data/{truth_file}#boards/{board}/crosscheck/designator_count")
        total += pins
    put("verified_pins", total, 0, f"data/{truth_file}#boards/*/crosscheck")

    for model, name in (("OPA627", "opa627"), ("OPA2227", "opa2227")):
        add = bind("model_verification.json", ("models", model))
        for suffix, path, digits in (
            ("vos", ("spice_dc", "offset_uV"), 2),
            ("ibp", ("spice_dc", "ib_pos_pA"), 2),
            ("ibn", ("spice_dc", "ib_neg_pA"), 5 if name == "opa2227" else 2),
            ("iq", ("spice_dc", "iq_pos_mA"), 2),
            ("aol", ("spice_ac", "aol_dB"), 2),
            ("gbw", ("spice_ac", "unity_MHz"), 3),
            ("pm", ("spice_ac", "phase_margin_deg"), 2),
            ("slew", ("spice_large_signal", "rising_V_per_us"), 3),
            ("swing", ("spice_large_signal", "swing_positive_V"), 3),
            ("vos_typ", ("test_and_datasheet", "vos_uV", 0), 0),
            ("vos_max", ("test_and_datasheet", "vos_uV", 1), 0),
            ("ib_typ", ("test_and_datasheet", "ib_pA", 0), 0),
            ("ib_max", ("test_and_datasheet", "ib_pA", 1), 0),
            ("gbw_typ", ("test_and_datasheet", "gbw_MHz"), 0),
        ):
            add(f"{name}_{suffix}", path, digits)
        for i, hz in enumerate((10, 100, 1000, 10000)):
            add(f"{name}_en_{hz}", ("spice_noise", i, "en_nV_per_sqrtHz"), 3)
        add(f"{name}_en_raw", ("spice_noise", 2, "en_vendor_unmodified_nV_per_sqrtHz"), 1)
        add(f"{name}_in", ("spice_noise", 2, "in_neg_pA_per_sqrtHz"), 2 if name == "opa627" else 3, 1000 if name == "opa627" else 1)

    for regulator in ("U17", "U18", "U22", "U16"):
        file = "phase2/E_analytical.json"
        src = load(file)
        row_metrics(file, select(src["example_20V_0p2ohm_at_60C"], regulator=regulator), regulator.lower(),
                    (("vin", "abs_input_V", 3, 1), ("p", "dissipation_W", 4, 1),
                     ("theta", "theta_JA_allowable_C_per_W_at_60C_ambient_125C_limit", 1, 1)),
                    f"example_20V_0p2ohm_at_60C/{regulator}")
        if regulator in ("U17", "U18"):
            for resistance, code in ((.05, "005"), (.2, "02"), (.5, "05")):
                row_metrics(file, select(src["thresholds"], regulator=regulator, Rbat_each_ohm=resistance),
                            regulator.lower()+"_"+code, (("table", "input_table_min_ideal_BAT_V", 2, 1),),
                            f"thresholds/{regulator}/{resistance}")
            row_metrics(file, select(src["thresholds"], regulator=regulator, Rbat_each_ohm=.5),
                        regulator.lower(), (("drop", "model_typical_dropout_ideal_BAT_V", 3, 1),),
                        f"thresholds/{regulator}/0.5")
    r = select(src["ripple"], regulator="U17", regulator_source_type="datasheet_min")
    put("psrr_tia", r["OPA627_total_rejection_to_output_dB"], 1, f"data/{file}#ripple/U17/datasheet_min/OPA627_total_rejection_to_output_dB")
    put("psrr_piezo", r["piezo_and_BIAS_rejection_dB"]["-Z-X"], 1, f"data/{file}#ripple/U17/datasheet_min/piezo_and_BIAS_rejection_dB/-Z-X")

    add = bind("phase2/A_tia.json", ("loads_and_dc", "open"))
    for key, path, digits, scale in (
        ("tia_gain", ("dc", "slope_ohm"), 6, 1e-6), ("tia_bw", ("terminal", "bandwidth_Hz"), 2, 1),
        ("tia_offset", ("dc", "equivalent_input_offset_A"), 3, 1e12),
        ("tia_nonlinear_lo", ("dc", "limits", "positive_current", "last_linear_bracket_A"), 1, 1e9),
        ("tia_nonlinear_hi", ("dc", "limits", "positive_current", "first_1pct_deviation_A"), 1, 1e9),
        ("tia_swing", ("dc", "limits", "negative_current", "endpoint_opamp_V"), 2, 1),
        ("tia_high_variance", ("fraction_output_noise_variance_250kHz_to_1MHz",), 1, 100),
    ):
        add(key, path, digits, scale)

    a = bind("phase2/A_tia.json")
    for key, test, field in (
        ("tia_rise", "open_0p1_to_1nA", "rise_10_90_s"),
        ("tia_settle1", "open_0p1_to_1nA", "settle_1pct_s"),
        ("tia_settle01", "open_0p1_to_1nA", "settle_0p1pct_s"),
        ("tia_overload", "overload", "recover_1pct_of_baseline_signal_s"),
        ("tia_overload_span", "overload", "recovery_settle_0p1pct_s"),
    ):
        a(key, ("step", test, field), 2 if test == "overload" else 3, 1e3)
    a("tia_weak_pulse", ("weak_pulse", "fraction_of_quasistatic_peak"), 2, 100)
    for i, hz in enumerate((50, 300, 1000)):
        a(f"tia_tone_{hz}", ("tone", i, "amplitude_vs_RF"), 2, 100)
        a(f"tia_phase_{hz}", ("tone", i, "phase_excluding_inversion_deg"), 2)
    for row in load("phase2/A_tia.json")["voltage_noise_dominance"]:
        cap = row["case"]["external_Cin_pF"]
        put(f"tia_en_cross_{cap}", row["voltage_noise_dominance_Hz"], 2, f"data/phase2/A_tia.json#voltage_noise_dominance/Cin={cap}", 1e-3)
    a = bind("phase2/A_analytical.json")
    a("tia_rc_pole", ("pole_Hz",), 4)
    a("tia_r_thermal", ("intrinsic_R3_thermal_A_sqrtHz",), 2, 1e15)
    a("tia_shot_cross", ("shot_equal_resistor_thermal_at_A",), 3, 1e9)
    a("tia_offset_typ", ("offset_voltage_plus_same_sign_ib_A", "AU_typical_example"), 1, 1e12)
    a("tia_offset_bound", ("offset_voltage_plus_same_sign_ib_A", "AU_bound_25C"), 0, 1e12)
    a = bind("phase3/tia_dc_publication_check.json", ("sweeps",))
    a("dense_dc_points", ("open", "accepted_DC_points"))
    for cap_case in ("open", "adc"):
        a(f"dense_outliers_{cap_case}", (cap_case, "original_phase2_dense_outliers_above_5mV"))

    for hz in (10, 100, 318, 1000, 10000, 100000, 1000000):
        csv_row("phase2/A_nominal_integrated_noise.csv", f"tian_{hz}",
                (("out", "output_rms_V", 4, 1e6), ("in", "input_referred_rms_A", 4, 1e12),
                 ("snr1", "snr1_quasistatic_A", 4, 1e12), ("snr10", "snr10_quasistatic_A", 4, 1e12)),
                band_high_Hz=hz)
    for rf in (10, 50, 100, 500, 1000):
        csv_row("phase2/BC_tia_sweep_summary.csv", f"rf{rf}",
                (("bw", "bandwidth_Hz", 2, 1), ("noise", "noise_100Hz_A_sqrtHz", 2, 1e15),
                 ("limit", "saturation_positive_input_A", 2, 1e9)), case_id=f"rf_{rf}M")
    for key, case in (("cin5", "cin_5p"), ("cin500", "cin_500p"), ("cf02", "cf_0.2p_cin_50p"), ("r2", "output_total_5000p")):
        columns = [("pm", "PM_deg", 1 if key!="cf02" else 2, 1)]
        if key.startswith("cin"):
            columns.append(("fc", "fc_Hz", 2 if key=="cin5" else 0, 1e-6 if key=="cin5" else 1e-3))
        if key == "cf02":
            columns.append(("bw", "bandwidth_Hz", 2, 1e-3))
        csv_row("phase2/BC_tia_sweep_summary.csv", key, columns, case_id=case)
    f = "phase2/C_tia_analytical.json"
    short = select(load(f)["cases"], case_id="output_total_5000p")["R2_short_counterfactual"]
    put("r2_short_pm", short["loop"]["PM_deg"], 1, f"data/{f}#output_total_5000p/R2_short_counterfactual/loop/PM_deg")

    adc = bind("phase3/ads8685_datasheet.json")
    adc("adc_bits", ("resolution_bits",))
    adc("adc_clock", ("max_sample_Hz",), 0, 1e-3)
    adc("adc_ref", ("Vref_internal_V", "typ"), 3)
    adc("afe_bw", ("AFE", "measured_typ_minus3dB_Hz"), 0, 1e-3)
    adc("afe_q", ("AFE", "fitted_Q"), 3)
    for i, reg in enumerate(("0x0", "0x1", "0x2", "0x3", "0x4", "0x8", "0x9", "0xA", "0xB")):
        csv_row("phase3/adc_resolution_ranges.csv", f"adc{i}",
                (("q", "lsb_V", 2, 1e6), ("iq", "lsb_input_A", 3, 1e12),
                 ("quant", "quant_uniform_rms_V", 2, 1e6), ("adc", "adc_dc_code_rms_V", 1, 1e6),
                 ("dither", "prequant_combined_sigma_over_LSB", 3, 1)), range=reg)
        adc(f"adc{i}_rin", ("ranges", i, "Rin_typ_Mohm"), 1)
    csv_row("phase3/adc_resolution_ranges.csv", "adc_tia",
            (("318", "TIA_1_318Hz_rms_V", 2, 1e6), ("15k", "TIA_1_15kHz_rms_V", 2, 1e6),
             ("1M", "TIA_1_1MHz_rms_V", 2, 1e6), ("AFE", "TIA_AFE_1_1MHz_rms_V", 2, 1e6)), range="0x0")
    for rate in (500, 100, 10):
        csv_row("phase3/adc_alias_phase2_bridge.csv", f"alias{rate}",
                (("direct", "direct_alias_fraction", 3, 100), ("afe", "AFE_alias_fraction", 5, 100),
                 ("db", "alias_suppression_dB", 2, 1)), sample_Hz=rate*1000, TIA_source="A_cable_50pF_noise")
    csv_row("phase3/adc_alias_phase2_bridge.csv", "alias_open",
            (("db", "alias_suppression_dB", 2, 1),), sample_Hz=500000, TIA_source="A_open_noise")
    for i, reg in ((0, "0x0"), (4, "0x4")):
        tone_file = "phase3/ads8685_analysis.json"
        tone_rows = load(tone_file)["tone_metrics"]
        row = next(r for r in tone_rows if r["range"]==reg and r["sample_Hz"]==500000 and r["input_tone_peak_A"] < Decimal("5e-11"))
        row_metrics(tone_file, row, f"fft{i}", (("sinad", "sinad_dB", 2, 1), ("sfdr", "sfdr_dBc", 2, 1)),
                    f"tone_metrics/{reg}/500000/10pA")
        for osr in (1, 786, 2500, 25000):
            csv_row("phase3/adc_OSR_analytical.csv", f"osr{i}_{osr}",
                    (("ratio", "adc_to_TIA_rms_ratio", 3, 1), ("min", "delta_I_min_A", 4, 1e12),
                     ("bits", "electrical_noise_ENOB", 2, 1)), range=reg, OSR=osr)

    f = "phase2/D_piezo_bias.json"
    drive = load(f)
    d = bind(f)
    d("drive_clip", ("dc", "X_Z_equal_10V_example_V", "-Z-X"), 3)
    d("drive_clip_lo", ("dc", "first_1pct_clipping_ideal_command_abs_V", 0), 2)
    d("drive_clip_hi", ("dc", "first_1pct_clipping_ideal_command_abs_V", 1), 2)
    d("drive_mc", ("tolerance", "monte_carlo_count"))
    d("drive_corners", ("tolerance", "ngspice_corner_candidates_count"))
    for cap in (0, 100):
        row = select(drive["ac"], cap_nF=cap, axis="x")["channels"]["X-Z"]
        put(f"drive_bw_{cap}", row["bandwidth_Hz"], 3, f"data/{f}#ac/X-Z/{cap}nF", 1e-3)
    row = select(drive["step"], cap_nF=100, stimulus_V=5)["channels"]["X-Z"]
    row_metrics(f, row, "drive_step", (("time", "settle_0p1pct_s", 1, 1e6),
                                       ("current", "max_abs_output_current_A", 2, 1e3)), "step/100nF/5V/X-Z")
    for label, mode in (("cap", "capacitors_only"), ("corner", "corner_candidates")):
        src = ("tolerance", "spot_Hz", "20000", mode)
        d(f"ct_{label}_xcm", (*src, "X_to_CM", "max_abs"), 3 if label=="cap" else 2, 100)
        d(f"ct_{label}_phase", (*src, "pair_phase_mismatch_deg", "max_abs"), 2)

    d = bind("phase2/D_analytical.json")
    d("drive_pole", ("feedback_pole_Hz",), 3, 1e-3)
    d("drive_cap", ("no_load_nominal_cap_example_V",))
    d("drive_axis", ("max_abs_axis_command_at_z_10V_using_13V_reference_V",))
    d("drive_axis_over", ("max_abs_axis_command_at_z_10p5V_using_13V_reference_V",), 1)
    for code in ("b10", "b5", "b3", "u10"):
        f = "phase3/piezo_analytical.json"
        row_metrics(f, select(load(f)["ranges"], range=code), f"dac_{code}", (("lsb", "lsb_V", 2, 1e6),), f"ranges/{code}")
    csv_row("phase3/piezo_staircase_metrics.csv", "stair",
            (("in", "input_ripple_rms_V", 3, 1e3), ("out", "output_ripple_rms_V", 3, 1e3),
             ("db", "ripple_change_dB", 1, 1), ("rate", "update_rate_Hz", 1, 1e-3)),
            range="b10", line_frequency_Hz=50, pixels_per_line=512, cap_nF=100)
    csv_row("phase3/piezo_major_carry_glitch.csv", "glitch",
            (("out", "output_peak_abs_V", 0, 1e6), ("db", "peak_change_dB", 1, 1)),
            range="b10", channel="X-Z", cap_nF=100)
    for suffix, electrode, digits, scale in (("plus_micro", "X-Z", 2, 1e6), ("minus", "-Z-X", 2, 1)):
        csv_row("phase3/piezo_shared_reference_coefficients.csv", "ref",
                ((suffix, "common_Vref_gain_near_DC_V_per_V", digits, scale),),
                range="b10", cap_nF=10, code_case="XeqZ5", projection=electrode)
    for suffix, electrode in (("one", "X-Z"), ("diff", "Xdiff"), ("bias", "BIAS")):
        for hz in (10, 100, 1000, 11300, 100000):
            cols = [("rms", "total_rms_V", 2, 1e6)]
            if hz == 1000:
                cols.extend((("adr", "ADR_rms_V", 2, 1e6), ("dac", "DAC_proxy_rms_V", 2, 1e6),
                             ("opa", "real_spice_OPA_rms_V", 2, 1e6),
                             ("pp", "total_6p6sigma_pp_V", 2, 1e6),
                             ("dr", "dynamic_range_dB", 1, 1), ("bits", "noise_limited_bits", 2, 1)))
            csv_row("phase3/piezo_noise_budget.csv", f"pn_{suffix}_{hz}", cols, range="b10",
                    cap_nF=10, code_case="X1", projection=electrode, f_high_Hz=hz)
    csv_row("phase3/piezo_dynamic_tracking.csv", "track",
            (("phase", "triangle_fundamental_phase_deg", 3, -1),
             ("delay", "fundamental_delay_s", 1, 1e6), ("corner", "corner_peak_loss_pct", 3, 1),
             ("thd", "sine_THD_first10_dBc", 1, 1)),
            projection="Xdiff", cap_nF=100, line_Hz=100)
    csv_row("phase3/piezo_Z_step_metrics.csv", "zstep",
            (("time", "settle_to_0p1pct_s", 1, 1e6),), cap_nF=100, projection="Zcm_X")
    for hz in (1, 50, 100):
        cols = (("p95", "MC_p95_apparent_Z_rms_V", 3, 1e3),) if hz==50 else (
            ("cap", "capacitors_only_max_apparent_Z_rms_V", 3 if hz==1 else 2, 1e6),)
        csv_row("phase3/piezo_crosstalk_raster_summary.csv", f"ct{hz}", cols, scan_Hz=hz)
    csv_row("phase3/piezo_clipping_metrics.csv", "clip",
            (("fraction", "clip_fraction_electrode_plus", 1, 100),
             ("gain", "diff_gain_clipped_relative", 1, 100), ("thd", "diff_THD_clipped_dBc", 1, 1)),
            X_peak_V=8, Z_DC_V=10, cap_nF=10)
    csv_row("phase3/piezo_DAC_DC_loading_sensitivity.csv", "zload",
            (("drop", "deviation_V", 2, -1e3), ("current", "DAC_load_current_A", 2, 1e3)),
            case="Z10_X1", axis="z")
    dac_data = bind("phase3/piezo_datasheet_parameters.json", ("AD5761RBRUZ",))
    dac_data("dac_min_load", ("analog_load_test_min_ohm", 0), 0, 1e-3)
    dac_data("dac_rout", ("DC_VOUT_output_R_ohm_typ",), 1)
    tract = load("circuit_truth.json")["modules"]["Piezo"]
    # The four 3 kΩ Z-input arms are listed in this design record.
    put("z_load", 3000/len(tract["channels"]), 0, "data/circuit_truth.json#modules/Piezo/channels + AD5761R small-signal parallel calculation")
    for s in (2, 10, 50):
        csv_row("phase3/piezo_spatial_mapping.csv", f"space{s}",
                (("step", "DAC_step_pm", 3, 1), ("noise", "displacement_rms_pm", 4, 1),
                 ("z", "pseudo_Z_from_1V_XY_triangle_50Hz_MC_p95_pm", 1, 1)),
                range="b10", band_Hz=1000, projection="Xdiff", sensitivity_nm_per_normalized_command_V=s)
    csv_row("phase3/piezo_bias_current_coupling.csv", "bias",
            (("current", "tunnel_current_rms_A", 1, 1e15),), range="b10", band_Hz=1000, conductance_S="1e-08")
    return result
