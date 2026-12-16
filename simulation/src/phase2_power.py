"""Module E. Linear-regulator behavior, then independent rail and thermal arithmetic."""
import json

import numpy as np

from config import DATA
from phase2_common import out, passive, pin, run, truth, write_csv, write_json
from phase2_tia import Case, theoretical

CTRL = "Controller"
BOUND = json.loads((DATA/"power_phase1.json").read_text())["理论解析计算"]["regulators"]
# polarity, nominal output, datasheet 25 C typical dropout, guaranteed input-table minimum,
# historical output/ground budgets, and the example vendor-package thermal resistance
REG = {
    "U17": (1, 15., 2., 17.5, BOUND["U17 SL7815"], None),
    "U18": (-1, 15., 1.1, 18.5, BOUND["U18 L7915CV"], 50),
    "U22": (1, 5., 2., 7., BOUND["U22 MC7805CDTG"], 92),
    "U16": (1, 3.3, .4, 4.17, BOUND["U16 BD733L5FP-CE2"], 24.5),
}
RBAT = (.05,.2,.5)
PREAMP_CURRENT = .0075


def topology(rbat):
    positive, negative = pin(CTRL,"U14",3), pin(CTRL,"U14",1)
    lines = ["Vscan soc 0 20", "Ebat_p battery_p 0 soc 0 1", "Ebat_n battery_n 0 soc 0 -1",
             f"Rbat_p battery_p {positive} {rbat}", f"Rbat_n battery_n {negative} {rbat}",
             "* Input LED current upper-bound fixture: LED5/6 forward drop is set to zero.",
             passive(CTRL,"R27"), passive(CTRL,"R33"),
             f"Vled5 {pin(CTRL,'LED5',2)} 0 0", f"Vled6 {pin(CTRL,'LED6',1)} 0 0"]
    for ref, pins in ((r,row["pins"]) for r,row in truth()[CTRL]["components"].items() if r.startswith("C")):
        supply = {"V++","V--","+15V","-15V","5V","3.3V"}
        if "AGND" in pins.values() and set(pins.values()) <= supply | {"AGND"}:
            lines.append(passive(CTRL,ref))
    for ref in ("C1","C2","C3","C4","C5","C6"):
        lines.append(passive("PreAmp",ref,name=f"Cpa_{ref}"))
    probes = ["v(vpbat)", "v(vnbat)"]
    for part, (sig, nominal, drop, _, old, _) in REG.items():
        ip, op = (2,3) if sig<0 else (1,3)
        inp, output = pin(CTRL,part,ip), pin(CTRL,part,op)
        sign = "+" if sig>0 else "-"
        lines += [
            f"Breg_{part} int_{part} 0 V={{{sign}min({nominal},max(0,{sign}v({inp})-{drop}))}}",
            f"Vs_{part} int_{part} {output} 0",
            f"Fload_{part} {inp} 0 Vs_{part} 1",
            f"Iiq_{part} {inp} 0 {sig*old['conditional_Ignd_mA']*1e-3:.12g}",
            f"Icontroller_{part} {output} 0 {sig*old['conditional_Iout_mA']*1e-3:.12g}",
        ]
        if nominal == 15:
            lines.append(f"Ipreamp_{part} {output} 0 {sig*PREAMP_CURRENT:.12g}")
        probes += [f"v({output})", f"i(Vs_{part})"]
    return lines, probes


def supply_sweeps():
    dc_rows, reg_rows, crossing_rows = [], [], []
    for rb in RBAT:
        lines, probes = topology(rb)
        result = run("power","battery_"+str(rb).replace(".","p"),lines, [
            "dc Vscan 17 22 .025",out("sweep",probes),
        ],{"sweep":(11,201)})["sweep"]
        if not np.isclose(result[-1,0],22):
            raise ValueError("Battery-voltage sweep incomplete")
        for row in result:
            dc_rows.append((rb,*row))
            for j,(name, (sign, nominal, drop, guaranteed, old, theta)) in enumerate(REG.items()):
                v = abs(row[1 if sign>0 else 2])
                vo, iout = abs(row[3+2*j]), abs(row[4+2*j])
                iq = old["conditional_Ignd_mA"]*1e-3
                loss = v*(iout+iq)-vo*iout
                reg_rows.append((rb,row[0],name,v,vo,iout,iq,loss,v-guaranteed,
                                 (125-60)/loss, float(125-(60+theta*loss)) if theta else None))
        for name,(sign, nominal, drop, guaranteed, _, _) in REG.items():
            domain = abs(result[:,1 if sign>0 else 2])
            b1 = float(result[0,0] + nominal+drop-domain[0])
            b2 = float(result[0,0] + guaranteed-domain[0])
            crossing_rows.append({"Rbat_each_ohm":rb,"regulator":name,
                                  "model_typical_dropout_ideal_BAT_V":b1,
                                  "input_table_min_ideal_BAT_V":b2,
                                  "input_table_min_applicable":name!="U16"})
    dc_cols = ("Rbat_each_ohm","battery_OCV_each_V","positive_raw_V","negative_raw_V",*(
        col for name in REG for col in (name+"_output_V",name+"_load_current_A")))
    write_csv("E_supply_tree","behavioral_spice",dc_cols,dc_rows)
    reg_cols = ("Rbat_each_ohm","battery_OCV_each_V","regulator","abs_input_V","abs_output_V",
                "load_current_A","ground_current_A","dissipation_W","margin_above_table_min_V",
                "theta_JA_allowable_C_per_W_at_60C_ambient_125C_limit",
                "example_thermal_margin_C_at_60C_ambient_125C_limit")
    write_csv("E_regulator_losses_thermal","analytical",reg_cols,reg_rows)
    nominal = [dict(zip(reg_cols,r)) for r in reg_rows if r[0]==.2 and np.isclose(r[1],20)]
    write_json("E_supply_tree","behavioral_spice",{
        "temperature_C_for_engine":25, "battery_open_circuit_sweep_V":[17,22,.025],
        "battery_R_ohm_per_pack":RBAT,
        "behavior":"each regulator is an ideal-output voltage clamp with typical dropout and mirrored load current plus budgeted ground current",
        "load":"Phase 1 conditional Controller budgets, plus 7.5 mA on each PreAmp supply; fixed loads; LED5/6 upper bound uses zero forward drop",
        "capacitance":"Controller raw and regulated rail capacitors and PreAmp rail capacitors obtained from truth JSON; internal ADC REF capacitors are outside this supply-tree model",
        "limits":"no startup, control loop, ESR, noise, current limit, reverse conduction, inter-rail sequencing or temperature dependence modeled",
    })
    return nominal,crossing_rows


def power_analytical(nominal,crossings):
    # These are reference/sensitivity cases, not guaranteed AC op-amp PSRR at 120 Hz.
    f = np.array([120.])
    _, zt, ng, _, _ = theoretical(Case(), f)
    tia_ng, tia_zt = float(abs(ng[0])), float(abs(zt[0]))
    zd = 1/(1+1j*2*np.pi*120*3000*4.7e-9)
    noise_gains = {"X-Z":abs(1+zd),"-Z-X":abs(1+2*zd),"Y-Z":abs(1+zd),
                   "-Z-Y":abs(1+2*zd),"BIAS":abs(1+zd)}
    rail_data = (("U17",54,70),("U18",54,60),("U22",62,83),("U16",50,63))
    ripple = []
    for name, min_db, typ_db in rail_data:
        for kind, db in (("datasheet_min",min_db),("datasheet_typical",typ_db)):
            gain=10**(-db/20)
            result = {"regulator":name,"freq_Hz":120,"regulator_source_type":kind,"regulator_PSRR_dB":db,
                      "rail_V_per_battery_V":gain}
            if name in ("U17","U18"):
                opa627_in = gain*(10**(-100/20) if kind=="datasheet_min" else 10**(-116/20))
                opa2227_in = gain*(2e-6 if kind=="datasheet_min" else .5e-6)
                result.update({"OPA627_input_offset_V_per_battery_V":opa627_in,
                               "TIA_output_V_per_battery_V":opa627_in*tia_ng,
                               "TIA_equiv_current_A_per_battery_V":opa627_in*tia_ng/tia_zt,
                               "OPA627_total_rejection_to_output_dB":float(-20*np.log10(opa627_in*tia_ng)),
                               "OPA2227_input_offset_V_per_battery_V":opa2227_in,
                               "piezo_and_BIAS_V_per_battery_V":{label:opa2227_in*ng for label,ng in noise_gains.items()},
                               "piezo_and_BIAS_rejection_dB":{label:float(-20*np.log10(opa2227_in*ng))
                                                            for label,ng in noise_gains.items()}})
            ripple.append(result)
    write_json("E_analytical", "analytical", {
        "thresholds":crossings,"example_20V_0p2ohm_at_60C":nominal,
        "thermal_calculation":"P=abs(Vin)*(Iload+Ignd)-abs(Vout)*Iload. Example design target 125 C and assumed 60 C ambient, thermal resistance needed expressed separately from datasheet package references. No board-specific junction temperatures guaranteed.",
        "vendor_theta_JA_C_per_W":{"U17":None,"U18":50,"U22":92,"U16":24.5},
        "threshold_note":"L7915CV 18.5 V table guarantee and 1.1 V typical dropout are different; SL7815 17.5 V table guarantee and 2.0 V typical dropout are different; U16 4.17 V is operating lower bound, its output accuracy table uses 8–16 V",
        "ripple":ripple,
        "ripple_assumption":"single rail disturbed, regulator data 120 Hz, op-amp DC PSRR extrapolated to 120 Hz only as a sensitivity calculation; use each part's conditions. MC7805C ripple table ends at 18 V and ROHM test is at 100 mA, outside the nominal 20V/low-load scenario.",
        "battery_vs_switching":"ideal battery plus R has zero autonomous switching carrier. External pickup, return-path impedance, BMS switching and regulator intrinsic noise remain unknown. No dB comparison without switching-supply spectrum, frequency and impedance.",
    })


if __name__ == "__main__":
    power_analytical(*supply_sweeps())
