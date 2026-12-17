"""Name/metadata rules that decide which IFC class a CAD part becomes.

Rules are checked in order; the first hit wins. Each rule matches a regex against the
part's searchable text (instance name, generic name, DESCRIPTION-like metadata). A
you can supply extra rules in a JSON file, which are tried before the built-ins:

    [{"pattern": "GUIDE RAIL", "ifc": "IfcMember", "type": "USERDEFINED", "objectType": "GUIDE RAIL"}]
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

# Metadata keys that usually carry a human description of the part.
DESCRIPTION_KEYS = ("DESCRIPTION", "Description", "DESCRIPTION1", "PART_DESCRIPTION", "TITLE", "Title", "NAME_DESC")


@dataclass(frozen=True)
class Rule:
    pattern: str
    ifc: str
    type: str | None = None          # PredefinedType
    objectType: str | None = None    # used when type is USERDEFINED

    def compiled(self) -> re.Pattern:
        return re.compile(self.pattern, re.IGNORECASE)


@dataclass(frozen=True)
class Classification:
    ifc: str
    predefined: str | None
    object_type: str | None
    rule: str | None   # pattern that matched, for the report


# Standards first (most reliable), then words in names/descriptions.
BUILTIN_RULES: list[Rule] = [
    # ISO/DIN bolts and screws
    Rule(r"\b(?:DIN[_ ]?EN[_ ]?)?ISO[_ ]?(?:4014|4016|4017|4018|8765|8676)\b|\bDIN[_ ]?(?:931|933|558|601)\b", "IfcMechanicalFastener", "BOLT"),
    Rule(r"\b(?:DIN[_ ]?EN[_ ]?)?ISO[_ ]?(?:4762|7380|10642|7045|7046|7047|7049|7050|1207|1580|2009|2010|14579|14580|14583)\b"
         r"|\bDIN[_ ]?(?:912|7984|7985|965|966|84|85|963|7500|7981|7982|7983)\b", "IfcMechanicalFastener", "SCREW"),
    Rule(r"\b(?:DIN[_ ]?EN[_ ]?)?ISO[_ ]?(?:15977|15978|15979|15980|15981|15982|15983|15984)\b|\bDIN[_ ]?7337\b",
         "IfcMechanicalFastener", "RIVET"),
    Rule(r"\b(?:DIN[_ ]?EN[_ ]?)?ISO[_ ]?(?:4032|4033|4034|4035|4036|7040|7042|10511|10512|8673|8674)\b"
         r"|\bDIN[_ ]?(?:934|936|439|985|982|980|6923|1587|557)\b", "IfcMechanicalFastener", "USERDEFINED", "NUT"),
    Rule(r"\b(?:DIN[_ ]?EN[_ ]?)?ISO[_ ]?(?:7089|7090|7091|7092|7093|7094|10673)\b"
         r"|\bDIN[_ ]?(?:125|126|127|128|433|440|6796|6798|6797|9021|7349)\b", "IfcMechanicalFastener", "USERDEFINED", "WASHER"),
    Rule(r"\b(?:DIN[_ ]?EN[_ ]?)?ISO[_ ]?(?:2338|8734|8752|8735)\b|\bDIN[_ ]?(?:6325|7|1481)\b", "IfcMechanicalFastener", "DOWEL"),
    Rule(r"\bANCHOR[_ ]?BOLT\b", "IfcMechanicalFastener", "ANCHORBOLT"),
    # words
    Rule(r"LOCK[_ ]?NUT|\bNUT\b|\bMUTTER\b", "IfcMechanicalFastener", "USERDEFINED", "NUT"),
    Rule(r"WASHER|\bSCHEIBE\b", "IfcMechanicalFastener", "USERDEFINED", "WASHER"),
    Rule(r"T[-_ ]?HEAD[_ ]?BOLT|HAMMER[_ ]?HEAD|\bBOLT\b|\bSCHRAUBE\b", "IfcMechanicalFastener", "BOLT"),
    Rule(r"\bSCREW\b", "IfcMechanicalFastener", "SCREW"),
    Rule(r"\bRIVET\b|\bNIETE?\b", "IfcMechanicalFastener", "RIVET"),
    Rule(r"\bPIN\b|\bDOWEL\b", "IfcMechanicalFastener", "DOWEL"),
    Rule(r"BRACKET|\bCLIP\b|FIXING|\bCLAMP\b|\bCONSOLE\b|\bKONSOLE\b", "IfcDiscreteAccessory", "BRACKET"),
    Rule(r"\bPLATE\b|\bSHIM\b", "IfcPlate", "USERDEFINED", "PLATE"),
    Rule(r"\bBEAM\b|\bPROFILE\b|\bRAIL\b|\bCHANNEL\b|\bANGLE\b", "IfcMember", "USERDEFINED", "MEMBER"),
]

DEFAULT = Classification("IfcBuildingElementProxy", "USERDEFINED", None, None)


class Classifier:
    def __init__(self, extra_rules: list[Rule] | None = None):
        self.rules = list(extra_rules or []) + BUILTIN_RULES
        self._compiled = [(r, r.compiled()) for r in self.rules]

    @classmethod
    def from_file(cls, path: str | None) -> "Classifier":
        if not path:
            return cls()
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
        return cls([Rule(**r) for r in raw])

    def classify(self, name: str, generic: str | None, metadata: dict[str, str]) -> Classification:
        text = " ".join(t for t in (name, generic, *(metadata.get(k, "") for k in DESCRIPTION_KEYS)) if t)
        for rule, rx in self._compiled:
            if rx.search(text):
                return Classification(rule.ifc, rule.type, rule.objectType, rule.pattern)
        return DEFAULT


def split_instance_name(name: str) -> tuple[str, str | None]:
    """Creo shows family/standard-part instances as 'INSTANCE<GENERIC>'.

    'BRK100-A<BRK100>' -> ('BRK100-A', 'BRK100'); 'Body 1' -> ('Body 1', None).
    """
    m = re.match(r"^\s*(?P<inst>[^<>]+?)\s*<(?P<gen>[^<>]+)>\s*$", name)
    if m:
        return m.group("inst"), m.group("gen")
    return name.strip(), None


def description(metadata: dict[str, str]) -> str | None:
    for k in DESCRIPTION_KEYS:
        v = metadata.get(k)
        if v:
            return v
    return None


def classify_node(classifier: "Classifier", node) -> Classification:
    """IFC class for a model Node: assemblies are IfcElementAssembly, parts go through the rules."""
    if node.kind == "assembly":
        return Classification("IfcElementAssembly", "USERDEFINED", node.generic or node.name, None)
    c = classifier.classify(node.name, node.generic, node.metadata)
    return Classification(c.ifc, c.predefined, c.object_type or node.generic or node.name, c.rule)
