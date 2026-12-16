"""Join the EasyEDA archive, BOMs, and TEL exports with source provenance."""
import csv
import hashlib
import json
import re

from config import DATA, SOURCE_ROOT
from read_easyeda import attributes, connector_wires, footprint_pads, pcb_pins, read_project, symbol_pins

SOURCES = {
    "PreAmp": ("BOM_PreAmp_Schematic1_2026-11-29.csv", "Netlist_Schematic1_2026-11-29.tel",
               "Schematic1", "PCB1"),
    "Controller": ("BOM_Analog_Controller_2026-11-29.csv", "Netlist_Controller_2026-11-29.tel",
                   "Controller", "PCB1_1"),
}
ARCHIVE = "ProPrj_Scanning Tunneling Microscope_2026-11-29.epro2"
MANUALS = {
    "OPA627": "SBOS165A §§6.5–6.6",
    "OPA2227P": "SBOS110B §§6.6, 6.8",
    "ads8681": "ADS868x 合订版，ADS8685IPWR 对应 PW-16 与 500 kSPS，ADS8681 对应 1 MSPS",
    "AD5761RBRUZ": "ADI Rev. A，16 引脚定义、外部基准和软件输出量程",
    "ADR421BRZ-REEL": "ADI 中文 Rev. H，2.500 V，VIN/地/VOUT 分别为 2/4/6",
    "SL7815": "Slkor §7815 电气特性，完整输出保证条件的输入下限 +17.5 V",
    "L7915CV": "ST Rev. 21 表 7，完整输出保证条件需负输入幅值至少 18.5 V",
    "MC7805CDTG": "onsemi MC7805C 行与订购表，DPAK，输出精度表输入上端 20 V",
    "BD733L5FP-CE2": "ROHM Rev. 004，物理 2 脚 NC、FIN 为 GND，3.3 V",
    "LT1469IN8#PBF": "历史板资料，Phase 1 两份 BOM 和网表无该型号",
    "OPA2192IDR": "候选替代资料，Phase 1 两份 BOM 和网表无该型号",
}


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def bom(path):
    components = {}
    with path.open(encoding="utf-16", newline="") as file:
        for row in csv.DictReader(file, delimiter="\t"):
            refs = [ref.strip() for ref in row["Designator"].split(",")]
            if len(refs) != int(row["Quantity"]):
                raise ValueError(f"BOM quantity mismatch at {refs}")
            for ref in refs:
                if ref in components:
                    raise ValueError(f"Duplicate BOM ref {ref}")
                components[ref] = {key: value.strip() or None for key, value in row.items()
                                   if key not in ("Designator", "No.", "Quantity")}
    return components


def tel(path):
    sections = {}
    for section in re.split(r"(?m)^\$", path.read_text(encoding="utf-8-sig"))[1:]:
        name, _, contents = section.partition("\n")
        records = []
        for line in contents.splitlines():
            if line.startswith((" ", "\t")):
                records[-1] += " " + line.strip()
            elif line.strip():
                records.append(line.strip())
        sections[name] = records
    packages = {}
    for record in sections["PACKAGES"]:
        fields, refs = record.split(";", 1)
        info = [field.strip().strip("'") for field in fields.strip().split(" ! ")]
        for ref in refs.replace(",", " ").split():
            packages[ref] = dict(zip(("footprint", "descriptor", "value"), info))
    nets = {key.strip().strip("'"): value.replace(",", " ").split()
            for line in sections["NETS"] for key, value in [line.split(";", 1)]}
    return packages, nets


def schematic_evidence(pages, documents):
    instances = {}
    page_records = []
    for page in pages:
        named = attributes(page)
        title = page["meta"]["title"]
        for head, body in page["records"]:
            if head["type"] != "COMPONENT" or not body:
                continue
            instance = named.get(head["id"], {})
            if not instance.get("Designator"):
                continue
            symbol = documents.get(instance.get("Symbol"))
            pin_names = symbol_pins(symbol, body["partId"]) if symbol else {}
            instances.setdefault(instance["Designator"], []).append({
                "page": title, "id": head["id"], "part_id": body["partId"],
                "symbol_uuid": instance.get("Symbol"), "footprint_uuid": instance.get("Footprint"),
                "device_uuid": instance.get("Device"), "manufacturer_part": instance.get("Manufacturer Part"),
                "value": instance.get("Value"), "pin_names": pin_names,
            })
        labels = sorted({body["value"] for head, body in page["records"]
                         if head["type"] == "ATTR" and body and body["key"] == "NET"
                         and body.get("valueVisible") and body.get("value")})
        texts = [body["value"] for head, body in page["records"]
                 if head["type"] == "TEXT" and body and "value" in body]
        page_records.append({"title": title, "uuid": page["uuid"], "visible_net_labels": labels,
                             "standalone_text": texts})
    return instances, page_records


def audit_board(source, documents):
    bom_file, tel_file, sch_title, pcb_title = source
    parts = bom(SOURCE_ROOT / bom_file)
    packages, nets = tel(SOURCE_ROOT / tel_file)
    if parts.keys() != packages.keys():
        raise ValueError(f"BOM vs TEL designators differ on {sch_title}")
    sch = next(doc for doc in documents.values() if doc["type"] == "SCH" and doc["meta"]["title"] == sch_title)
    pages = [doc for doc in documents.values() if doc["type"] == "SCH_PAGE"
             and doc["meta"]["schematic"] == sch["uuid"]]
    instances, evidence = schematic_evidence(pages, documents)
    pcb = next(doc for doc in documents.values() if doc["type"] == "PCB" and doc["meta"]["title"] == pcb_title)
    pcb_evidence = pcb_pins(pcb)
    comparisons = {"pcb_named_net_matches": 0, "pcb_anonymous_net_matches": 0,
                   "pcb_net_differences": [], "pcb_pads_without_tel": [],
                   "archive_symbol_missing": [], "designator_count": len(parts)}
    pcb_auto_to_tel, tel_auto_to_pcb = {}, {}
    for ref, info in parts.items():
        if ref not in instances:
            comparisons["archive_symbol_missing"].append(ref)
        package = packages[ref]
        if package["footprint"] != info["Footprint"] or (
                info["Value"] and package["value"] != info["Value"]):
            raise ValueError(f"Footprint or nominal value conflict on {sch_title}.{ref}")
        known_models = {item["manufacturer_part"] for item in instances.get(ref, [])
                        if item["manufacturer_part"]}
        known_values = {item["value"] for item in instances.get(ref, []) if item["value"]}
        if known_models and info["Manufacturer Part"] not in known_models:
            raise ValueError(f"Manufacturer part conflict on {sch_title}.{ref}")
        if known_values and info["Value"] and info["Value"] not in known_values:
            raise ValueError(f"Nominal value conflict on {sch_title}.{ref}")
        info["tel_package"] = package
        info["archive_instances"] = instances.get(ref, [])
        info["pcb_pads"] = pcb_evidence.get(ref, {})
        info["pins"] = {}
    for net, members in nets.items():
        for item in members:
            ref, pin = item.split(".", 1)
            previous = parts[ref]["pins"].setdefault(pin, net)
            if previous != net:
                raise ValueError(f"Pin {item} assigned to two nets in {sch_title}")
            pads = parts[ref]["pcb_pads"].get(pin, [])
            pcb_nets = {entry["net"] for entry in pads}
            if pcb_nets == {net}:
                key = "pcb_anonymous_net_matches" if net.startswith("$") else "pcb_named_net_matches"
                comparisons[key] += 1
            elif len(pcb_nets) == 1 and net.startswith("$") and next(iter(pcb_nets)).startswith("$"):
                pcb_net = next(iter(pcb_nets))
                pcb_auto_to_tel.setdefault(pcb_net, set()).add(net)
                tel_auto_to_pcb.setdefault(net, set()).add(pcb_net)
            else:
                comparisons["pcb_net_differences"].append({"pin": item, "tel": net, "pcb": sorted(pcb_nets)})
    for ref, data in parts.items():
        for pin, pads in data["pcb_pads"].items():
            connected = sorted({pad["net"] for pad in pads if pad["net"]})
            if pin not in data["pins"] and connected:
                comparisons["pcb_pads_without_tel"].append({"pin": f"{ref}.{pin}", "pcb": connected})
    comparisons["renamed_pcb_anonymous_nets"] = {
        tel_net: sorted(pcb_auto) for tel_net, pcb_auto in tel_auto_to_pcb.items()
    }
    comparisons["renamed_pcb_anonymous_net_conflicts"] = {
        "pcb_to_tel": {k: sorted(v) for k, v in pcb_auto_to_tel.items() if len(v) > 1},
        "tel_to_pcb": {k: sorted(v) for k, v in tel_auto_to_pcb.items() if len(v) > 1},
    }
    selection = {"P1": {"U3", "U4", "R2"}, "Connectors": {"U13", "U14"}}
    wire_evidence = {
        page["meta"]["title"]: connector_wires(page, documents, selection[page["meta"]["title"]])
        for page in pages if page["meta"]["title"] in selection
    }
    for attachments in wire_evidence.values():
        for endpoint, record in attachments.items():
            ref, number = endpoint.split(".")
            labels = {wire["label"] for wire in record["wire_groups"] if wire["label"]}
            if labels and labels != {parts[ref]["pins"].get(number)}:
                raise ValueError(f"Schematic wire labels conflict with TEL on {sch_title}.{endpoint}")
    return {"schematic_connector_wire_evidence": wire_evidence, "bom_file": bom_file, "netlist_file": tel_file, "schematic_pages": evidence,
            "pcb": {"title": pcb_title, "uuid": pcb["uuid"]}, "components": parts,
            "nets": nets, "crosscheck": comparisons}


def select(board, refs):
    return {ref: board["components"][ref]["pins"] for ref in refs.split()}


def modules(preamp, ctrl):
    return {
        "PreAmp": {"board": "PreAmp", "components": select(preamp, "U2 U3 U4 R2 R3 C8 C1 C2 C3 C4 C5 C6")},
        "Power": {"board": "Controller", "components": select(
            ctrl, "U14 U16 U17 U18 U22 LED5 LED6 R27 R33 C49 C56 C60 C33 C62 C52 C32 C64"
        )},
        "ADC_interface": {"board": "Controller", "components": select(
            ctrl, "U6 U13 H2 R23 R24 R25 R29 R34 R35 R36 R37 R38 C27 C29 C30 C32 C36 C64 C65"
        )},
        "DAC_and_reference": {"board": "Controller", "components": select(
            ctrl, "U1 U2 U3 U4 U5 H2 R22 R26 R39 R40 R41 R42 C28 C25 C26 LED1 LED2 LED3 LED4 R1 R2 R3 R4"
        )},
        "Piezo": {"board": "Controller", "connector": "U12", "channels": {
            name: {"components": select(ctrl, refs)}
            for name, refs in {
                "X-Z": "U11 R9 R10 R11 R12 R13 C38 C39 U12",
                "-Z-X": "U8 R5 R6 R7 R8 C37 U12",
                "Y-Z": "U9 R18 R19 R20 R21 R28 C41 C42 U12",
                "-Z-Y": "U7 R14 R15 R16 R17 C40 U12",
            }.items()
        }},
        "Sample_Bias": {"board": "Controller", "components": select(ctrl, "U4 U10 U13 R30 R31 R32 C48")},
    }


def main():
    meta, documents = read_project(SOURCE_ROOT / ARCHIVE)
    boards = {name: audit_board(source, documents) for name, source in SOURCES.items()}
    preamp, ctrl = boards["PreAmp"], boards["Controller"]
    u3 = preamp["components"]["U3"]["archive_instances"][0]
    u16 = ctrl["components"]["U16"]["archive_instances"][0]
    archive_footprints = {
        name: {"uuid": doc["uuid"], "title": doc["meta"]["title"], "pads": footprint_pads(doc)}
        for name, doc in {"PreAmp.U3": documents[u3["footprint_uuid"]],
                          "Controller.U16": documents[u16["footprint_uuid"]]}.items()
    }
    mapping = {"1": ["4"], "2": ["2", "6", "7", "8", "9"],
               "3": ["3"], "4": ["5"], "5": ["2", "6", "7", "8", "9"]}
    sources = [SOURCE_ROOT / file for source in SOURCES.values() for file in source[:2]]
    sources += [SOURCE_ROOT / ARCHIVE, SOURCE_ROOT / "STM_功耗与母线电流核算.md",
                SOURCE_ROOT / "Reference/数据手册来源.md"]
    manuals = {stem: {"observations": observation, "pdf": f"Reference/{stem}.pdf",
                      "text": f"tmp/pdfs/{stem}.txt"} for stem, observation in MANUALS.items()}
    for entry in manuals.values():
        sources.extend(SOURCE_ROOT / entry[key] for key in ("pdf", "text"))
    other_pages = [doc for doc in documents.values() if doc["type"] == "SCH_PAGE"
                   and doc["meta"]["title"] == "tunnelAmp_1"]
    _, other_evidence = schematic_evidence(other_pages, documents)
    output = {
        "classification": "实物设计文件拓扑记录，包含分别标记的条件假设",
        "source_sha256": {str(path.relative_to(SOURCE_ROOT)): checksum(path) for path in sources},
        "archive": {"metadata": meta, "footprints": archive_footprints, "other_pages": other_evidence},
        "manuals": manuals, "boards": boards, "modules": modules(preamp, ctrl),
        "unverified_external_connections": {
            "PreAmp.U4_to_Controller.U13": {
                "basis": "按板端电源、地和信号用途推断，线束未证实。以下为 U4 对 U13 数字针脚。",
                "candidate_pin_mapping": mapping,
                "U13_BIAS": "样品偏置单独外接，接法未证实",
            }
        },
        "supply_scenario": {
            "kind": "工况假设，双 20 V 电池串联中点接 AGND",
            "connector": "Controller.U14", "pin_volts_vs_AGND": {"1": -20, "2": 0, "3": 20},
            "battery_internal_resistance_ohm": None,
            "single_20V": "现有板无负电压生成电路，单个 20 V 电池无法提供此工况",
        },
    }
    DATA.mkdir(exist_ok=True)
    (DATA / "circuit_truth.json").write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
