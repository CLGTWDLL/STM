"""Read EasyEDA Pro archive records without extracting or modifying the source."""
import json
from zipfile import ZipFile


def read_project(archive):
    with ZipFile(archive) as bundle:
        metadata = json.loads(bundle.read("project2.json"))
        names = [name for name in bundle.namelist() if name.endswith(".epru")]
        if len(names) != 1:
            raise ValueError(f"Expected one EasyEDA record file: {names}")
        documents = {}
        with bundle.open(names[0]) as stream:
            for raw in stream:
                line = raw.decode("utf-8").strip()
                if not line:
                    continue
                header, body = line.split("||", 1)
                event = json.loads(header)
                record = json.loads(body.removesuffix("|")) if body != "|" else None
                if event["type"] == "DOCHEAD":
                    document = {"type": record["docType"], "uuid": record["uuid"], "records": []}
                    documents[document["uuid"]] = document
                elif event["type"] == "META" and record:
                    document["meta"] = record
                else:
                    document["records"].append((event, record))
        return metadata, documents


def designators(document):
    return {
        record["value"]: record["parentId"]
        for head, record in document["records"]
        if head["type"] == "ATTR" and record and record.get("key") == "Designator"
    }


def attributes(document):
    by_parent = {}
    for head, record in document["records"]:
        if head["type"] == "ATTR" and record:
            by_parent.setdefault(record["parentId"], {})[record["key"]] = record["value"]
    return by_parent


def symbol_pins(symbol, section):
    attr = attributes(symbol)
    return {
        str(attr[head["id"]]["Pin Number"]): attr[head["id"]].get("Pin Name")
        for head, body in symbol["records"]
        if head["type"] == "PIN" and body and body["partId"] == section
        and "Pin Number" in attr.get(head["id"], {})
    }


def footprint_pads(footprint):
    return [
        {"id": head["id"], "number": pad["num"], "center_mil": [pad["centerX"], pad["centerY"]],
         "layer_id": pad["layerId"], "hole": pad["hole"], "shape": pad["defaultPad"]}
        for head, pad in footprint["records"] if head["type"] == "PAD" and pad
    ]


def pcb_pins(document):
    ref_by_id = {ident: ref for ref, ident in designators(document).items()}
    pins = {}
    for head, body in document["records"]:
        if head["type"] == "PAD_NET" and body:
            _, component, number, pad_id = json.loads(head["id"])
            if component in ref_by_id:
                ref = ref_by_id[component]
                pins.setdefault(ref, {}).setdefault(number, []).append(
                    {"pad_id": pad_id, "net": body["padNet"]}
                )
    return pins


def connector_wires(page, documents, refs):
    """Follow horizontal/vertical page lines at the selected symbol's pin anchors."""
    attrs = attributes(page)
    ref_by_id = {ident: name for name, ident in designators(page).items() if name in refs}
    segments = [(body["lineGroup"], body["startX"], body["startY"], body["endX"], body["endY"])
                for head, body in page["records"] if head["type"] == "LINE" and body
                and body.get("lineGroup")]
    result = {}
    for head, component in page["records"]:
        ident = head.get("id")
        if head["type"] != "COMPONENT" or not component or ident not in ref_by_id:
            continue
        rotation = component.get("rotation", 0)
        if rotation not in (0, 180) or component.get("isMirror"):
            raise ValueError(f"Unsupported connector transform in page {page['uuid']}: {ident}")
        sign = 1 if rotation == 0 else -1
        library = documents[attrs[ident]["Symbol"]]
        pin_attrs = attributes(library)
        for pin_head, pin in library["records"]:
            if pin_head["type"] != "PIN" or not pin or pin["partId"] != component["partId"]:
                continue
            number = pin_attrs[pin_head["id"]]["Pin Number"]
            x = component["x"] + sign * pin["x"]
            y = component["y"] + sign * pin["y"]
            groups = sorted({
                group for group, x1, y1, x2, y2 in segments
                if (x1 == x2 == x and min(y1, y2) <= y <= max(y1, y2))
                or (y1 == y2 == y and min(x1, x2) <= x <= max(x1, x2))
            })
            result[f"{ref_by_id[ident]}.{number}"] = {
                "position": [x, y],
                "wire_groups": [{"id": group, "label": attrs.get(group, {}).get("NET")} for group in groups],
            }
    return result
