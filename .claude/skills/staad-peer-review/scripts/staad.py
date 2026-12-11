"""
STAAD.Pro input file (.std) parser, model builder and writer.

Design goals
------------
* Read a .std file into a list of *logical commands* (continuation lines joined,
  ';'-separated commands split) while remembering the physical lines each came
  from, so that untouched parts of the file are written back byte-for-byte.
* Build an engineering model from the commands (joints, members, properties,
  materials, supports, releases, load cases, combinations, analysis, design).
* Provide small editing primitives (insert / replace / delete commands, rewrite
  member or joint lists) that the fixer uses. After every edit the document is
  re-emitted and re-parsed, so the model is always consistent with the text.

Only the Python standard library is required.
"""
from __future__ import annotations

import math
import re
from collections import OrderedDict, defaultdict

# --------------------------------------------------------------------------- #
# Units
# --------------------------------------------------------------------------- #
LEN_UNITS = [  # (prefix, metres)
    ("METER", 1.0), ("MET", 1.0), ("MMS", 0.001), ("MM", 0.001), ("CMS", 0.01),
    ("CM", 0.01), ("KM", 1000.0), ("DME", 0.1), ("FEET", 0.3048), ("FEE", 0.3048),
    ("FT", 0.3048), ("INCH", 0.0254), ("INC", 0.0254), ("IN", 0.0254),
]
FORCE_UNITS = [  # (prefix, kN)
    ("KNS", 1.0), ("KN", 1.0), ("MNS", 1000.0), ("DNS", 0.01), ("NEW", 0.001),
    ("MTO", 9.80665), ("KGS", 0.00980665), ("KG", 0.00980665), ("KIP", 4.448222),
    ("POU", 0.004448222), ("LBS", 0.004448222), ("LB", 0.004448222),
]


def parse_unit_tokens(tokens, cur_len, cur_force):
    """Return (len_factor_to_m, force_factor_to_kN, len_name, force_name)."""
    ln, fn = cur_len, cur_force
    for t in tokens[1:]:
        for p, f in LEN_UNITS:
            if t.startswith(p) and not t.startswith("KN"):
                ln = (f, t)
                break
        else:
            for p, f in FORCE_UNITS:
                if t.startswith(p):
                    fn = (f, t)
                    break
    return ln, fn


# --------------------------------------------------------------------------- #
# Lists ("1 TO 10 BY 2 15 _GROUP ALL")
# --------------------------------------------------------------------------- #
LIST_KEYWORDS = {"MEMB", "MEMBER", "MEMBERS", "JOINT", "JOINTS", "LIST", "BEAM",
                 "COLUMN", "ELEMENT", "ELEMENTS", "PLATE", "PLATES"}
INT_RE = re.compile(r"^[+]?\d+$")
NUM_RE = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([EeDd][+-]?\d+)?$")


def is_int(t):
    return bool(INT_RE.match(t))


def is_num(t):
    return bool(NUM_RE.match(t))


def num(t):
    return float(t.replace("D", "E").replace("d", "e"))


def is_list_token(t):
    return is_int(t) or t in ("TO", "BY", "ALL") or t.startswith("_")


def expand_list(tokens, groups=None):
    """Expand STAAD list tokens. Returns (set_of_ints, has_all, unresolved_groups)."""
    ids, has_all, unresolved = set(), False, []
    i = 0
    toks = [t for t in tokens if t not in LIST_KEYWORDS]
    while i < len(toks):
        t = toks[i]
        if t == "ALL":
            has_all = True
            i += 1
        elif t.startswith("_"):
            if groups and t in groups:
                ids |= set(groups[t])
            else:
                unresolved.append(t)
            i += 1
        elif is_int(t):
            a = int(t)
            if i + 2 < len(toks) and toks[i + 1] == "TO" and is_int(toks[i + 2]):
                b = int(toks[i + 2])
                step = 1
                i += 3
                if i + 1 < len(toks) and toks[i] == "BY" and is_int(toks[i + 1]):
                    step = int(toks[i + 1])
                    i += 2
                ids |= set(range(a, b + 1, max(step, 1)))
            else:
                ids.add(a)
                i += 1
        else:
            i += 1
    return ids, has_all, unresolved


def compress_list(ids):
    """[1,2,3,4,7,9,10,11] -> '1 TO 4 7 9 TO 11'."""
    s = sorted(set(ids))
    out, i = [], 0
    while i < len(s):
        j = i
        while j + 1 < len(s) and s[j + 1] == s[j] + 1:
            j += 1
        if j - i >= 2:
            out.append(f"{s[i]} TO {s[j]}")
        elif j - i == 1:
            out.append(f"{s[i]} {s[j]}")
        else:
            out.append(str(s[i]))
        i = j + 1
    return " ".join(out)


def fmt_num(v, nd=4):
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    s = f"{v:.{nd}f}".rstrip("0").rstrip(".")
    return s if s not in ("-0", "") else "0"


# --------------------------------------------------------------------------- #
# Logical commands
# --------------------------------------------------------------------------- #
class Cmd:
    __slots__ = ("text", "group", "kind", "section", "sub", "dirty", "idx", "line")

    def __init__(self, text, group=None, line=None):
        self.text = text          # original-case text of the logical command
        self.group = group        # physical-line group id (None for new commands)
        self.kind = None          # comment | header | data
        self.section = None
        self.sub = None
        self.dirty = group is None
        self.idx = None
        self.line = line          # 1-based physical line number in the source

    @property
    def U(self):
        return self.text.upper().strip()

    @property
    def T(self):
        return self.U.replace(",", " ").split()

    def __repr__(self):
        return f"<Cmd {self.idx} {self.kind}/{self.section}/{self.sub}: {self.text[:60]!r}>"


CONT_RE = re.compile(r"(^|\s)-\s*$")


def split_commands(text):
    """Split raw .std text into Cmd objects plus the list of physical-line groups."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if lines and lines[-1] == "":
        lines = lines[:-1]
    cmds, groups = [], []
    i = 0
    in_job = False
    while i < len(lines):
        start = i
        line = lines[i]
        stripped = line.strip()
        gid = len(groups)
        if stripped.startswith("*") or stripped == "":
            groups.append(lines[start:i + 1])
            cmds.append(Cmd(line, gid, start + 1))
            i += 1
            continue
        up = stripped.upper()
        if up.startswith("START JOB INFO"):
            in_job = True
        if in_job:
            # job information block: keep each line verbatim, no splitting
            groups.append(lines[start:i + 1])
            cmds.append(Cmd(line, gid, start + 1))
            if up.startswith("END JOB INFO"):
                in_job = False
            i += 1
            continue
        joined = line
        while CONT_RE.search(joined) and i + 1 < len(lines):
            joined = CONT_RE.sub(" ", joined).rstrip() + " " + lines[i + 1].strip()
            i += 1
        groups.append(lines[start:i + 1])
        parts = [p.strip() for p in joined.split(";")]
        parts = [p for p in parts if p]
        if not parts:
            cmds.append(Cmd(joined, gid, start + 1))
        for p in parts:
            cmds.append(Cmd(p, gid, start + 1))
        i += 1
    return cmds, groups


# --------------------------------------------------------------------------- #
# Section classification
# --------------------------------------------------------------------------- #
LOAD_SUBHEADERS = [
    (re.compile(r"^SELF"), "selfweight"),
    (re.compile(r"^MEMB\w*\s+LOAD"), "member_load"),
    (re.compile(r"^JOINT\s+LOAD"), "joint_load"),
    (re.compile(r"^ELEM\w*\s+LOAD"), "element_load"),
    (re.compile(r"^FLOOR\s+LOAD"), "floor_load"),
    (re.compile(r"^ONEWAY\s+LOAD"), "floor_load"),
    (re.compile(r"^1893\s+LOAD"), "eq_load"),
    (re.compile(r"^(IS1893|UBC|IBC|AIJ|COLOMBIAN|CFE|RPA|NTC|NRC)\s+LOAD"), "eq_load"),
    (re.compile(r"^WIND\s+LOAD"), "wind_load"),
    (re.compile(r"^REPEAT\s+LOAD"), "repeat"),
    (re.compile(r"^TEMP\w*\s+LOAD"), "temp_load"),
    (re.compile(r"^SPEC\w*"), "spectrum"),
    (re.compile(r"^(AREA|PRESSURE|SNOW)\s+LOAD"), "other_load"),
    (re.compile(r"^(STRAIN|SUPPORT\s+DISP|FIXED\s+END|PRESTRESS|POSTSTRESS|TIME\s+LOAD|GROUND|LOADTYPE)"), "other_load"),
]

NUMERIC_SECTIONS = {"joints", "members", "elements", "solids", "mprop", "eprop",
                    "supports", "releases", "truss", "member_misc"}


def classify(cmds):
    section = None
    sub = None
    for i, c in enumerate(cmds):
        c.idx = i
        U = c.U
        T = c.T
        c.sub = None
        if U.startswith("*") or U == "":
            c.kind, c.section = "comment", section
            continue
        if section == "job" and not U.startswith("END JOB INFO"):
            c.kind, c.section = "data", "job"
            continue
        c.kind = "header"
        first = T[0] if T else ""

        def hdr(sec):
            nonlocal section, sub
            section, sub = sec, None
            c.section = sec

        if re.match(r"^STAAD\b", U):
            hdr("staad")
        elif U.startswith("START JOB INFO"):
            hdr("job")
        elif U.startswith("END JOB INFO"):
            hdr(None); c.section = "job_end"
        elif first == "UNIT" or first == "UNITS":
            c.section = "unit"  # does not change current section
        elif re.match(r"^INPUT\s+WIDTH", U) or re.match(r"^SET\s", U) or re.match(r"^PAGE\s", U):
            c.section = "setting"
        elif re.match(r"^JOINT\s+COOR", U):
            hdr("joints")
        elif re.match(r"^MEMB\w*\s+INCI", U):
            hdr("members")
        elif re.match(r"^(ELEM\w*|PLATE)\s+INCI", U):
            hdr("elements")
        elif re.match(r"^SOLID\s+INCI", U):
            hdr("solids")
        elif re.match(r"^DEFINE\s+MATERIAL", U):
            hdr("material")
        elif re.match(r"^END\s+DEFINE\s+MATERIAL", U):
            hdr(None); c.section = "material_end"
        elif re.match(r"^MEMB\w*\s+PROP", U):
            hdr("mprop")
        elif re.match(r"^(ELEM\w*|PLATE)\s+PROP", U):
            hdr("eprop")
        elif re.match(r"^CONSTANT", U):
            hdr("constants")
        elif re.match(r"^SUPPORT", U):
            hdr("supports")
        elif re.match(r"^MEMB\w*\s+RELE", U):
            hdr("releases")
        elif re.match(r"^MEMB\w*\s+TRUSS", U):
            hdr("truss")
        elif re.match(r"^MEMB\w*\s+(CABLE|TENS|COMP|OFFSET|SPRING|CRACK)", U):
            hdr("member_misc")
        elif re.match(r"^START\s+(USER\s+)?GROUP", U):
            hdr("groups")
        elif re.match(r"^END\s+(USER\s+)?GROUP", U):
            hdr(None); c.section = "groups_end"
        elif re.match(r"^DEFINE\s+", U):
            hdr("define")
        elif re.match(r"^END\s+DEFINE", U):
            hdr(None); c.section = "define_end"
        elif re.match(r"^LOAD\s+COMB\w*\s+\d+", U):
            hdr("comb")
        elif re.match(r"^LOAD\s+LIST", U):
            hdr(None); c.section = "loadlist"
        elif re.match(r"^LOAD\s+GEN", U):
            hdr("loadgen")
        elif re.match(r"^LOAD\s+\d+", U) or re.match(r"^LOADING\s+\d+", U):
            hdr("load")
        elif re.match(r"^(PERFORM|PDELTA|P-DELTA|NONLINEAR|CALCULATE)\b", U) and "ANAL" in U:
            hdr(None); c.section = "analysis"
        elif re.match(r"^PDELTA\b", U) or re.match(r"^PERFORM\b", U):
            hdr(None); c.section = "analysis"
        elif re.match(r"^CHANGE\b", U):
            hdr(None); c.section = "change"
        elif re.match(r"^START\s+(CONCRETE|STEEL|TIMBER|ALUMINUM)\s+DESIGN", U):
            hdr("cdesign")
        elif re.match(r"^END\s+(CONCRETE|STEEL|TIMBER|ALUMINUM)\s+DESIGN", U):
            hdr(None); c.section = "cdesign_end"
        elif re.match(r"^PARAM", U):
            hdr("params")
        elif re.match(r"^(CHECK\s+CODE|SELECT\b|TAKE\s*OFF|FIXED\s+GROUP)", U):
            c.kind, c.section = "data", "design_cmd"
        elif first == "FINISH":
            hdr(None); c.section = "finish"
        elif first == "PRINT" or first == "PLOT":
            c.section = "print"
        elif section == "load" and any(rx.match(U) for rx, _ in LOAD_SUBHEADERS):
            for rx, name in LOAD_SUBHEADERS:
                if rx.match(U):
                    sub = name
                    break
            c.kind, c.section, c.sub = "header", "load", sub
        elif section in NUMERIC_SECTIONS:
            if first and (is_int(first) or first.startswith("_") or first in ("ALL", "MEMB", "LIST", "JOINT", "REPEAT", "REP") or is_num(first)):
                c.kind, c.section = "data", section
            else:
                hdr(None); c.section = "other"; c.kind = "header"
        elif section is not None:
            c.kind, c.section, c.sub = "data", section, sub
        else:
            c.kind, c.section = "header", "other"
    return cmds


# --------------------------------------------------------------------------- #
# Model
# --------------------------------------------------------------------------- #
def split_prop_spec(T):
    """Member property line -> (list_tokens, spec_tokens)."""
    for k, t in enumerate(T):
        if t in ("TA", "TABLE") or t.startswith("PRI") or t.startswith("TAP") or t.startswith("UPT") or t.startswith("ASSI"):
            return T[:k], T[k:]
    return T, []


def leading_list(T):
    k = 0
    while k < len(T) and (is_list_token(T[k]) or T[k] in LIST_KEYWORDS):
        k += 1
    return T[:k], T[k:]


def trailing_list_span(T):
    """Return index where a trailing member/joint list starts, or None."""
    last_kw = None
    for k, t in enumerate(T):
        if t in LIST_KEYWORDS:
            last_kw = k
    if last_kw is not None:
        return last_kw + 1
    if T and T[-1] == "ALL":
        return len(T) - 1
    return None


class Model:
    def __init__(self):
        self.struct = "SPACE"
        self.vertical = "Y"
        self.width = 79
        self.units_seen = False
        self.joints = OrderedDict()      # id -> (x,y,z) metres
        self.joints_raw = OrderedDict()  # id -> (x,y,z) file units at definition
        self.joint_len_unit = None
        self.members = OrderedDict()     # id -> (a,b)
        self.elements = OrderedDict()    # id -> [nodes]
        self.groups = {}                 # name -> set ids
        self.member_prop = {}            # id -> dict(spec=..., kind=..., YD=.., ZD=.., cmd=idx)
        self.prop_table = None
        self.materials = OrderedDict()   # name -> dict(E kN/m2, type, density)
        self.member_mat = {}             # id -> material name
        self.member_E = {}               # id -> E kN/m2
        self.member_beta = {}
        self.supports = OrderedDict()    # jid -> spec text
        self.releases = defaultdict(lambda: {"START": set(), "END": set()})
        self.truss = set()
        self.loads = OrderedDict()       # n -> dict
        self.combs = OrderedDict()       # n -> dict
        self.analysis = []               # (idx, text, kind)
        self.load_lists = []             # (idx, ids, has_all)
        self.design_cmds = []            # (idx, text, section)
        self.params = []                 # (idx, text)
        self.codes = set()
        self.define_blocks = []          # (idx, text)
        self.finish = None
        self.warnings = []               # parser warnings / unsupported syntax
        self.bad_refs = defaultdict(set) # kind -> ids referenced but undefined

    # ---- geometry helpers -------------------------------------------------
    def vidx(self):
        return {"X": 0, "Y": 1, "Z": 2}[self.vertical]

    def length(self, m):
        a, b = self.members[m]
        if a not in self.joints or b not in self.joints:
            return None
        pa, pb = self.joints[a], self.joints[b]
        return math.dist(pa, pb)

    def orientation(self, m):
        """'column' | 'beam' | 'inclined' | None."""
        L = self.length(m)
        if not L:
            return None
        a, b = self.members[m]
        v = self.vidx()
        dv = abs(self.joints[b][v] - self.joints[a][v])
        r = dv / L
        if r > 0.95:
            return "column"
        if r < 0.05:
            return "beam"
        return "inclined"

    def member_material_type(self, m):
        name = self.member_mat.get(m)
        if name:
            mat = self.materials.get(name)
            if mat and mat.get("type"):
                return mat["type"]
            if "CONC" in name:
                return "CONCRETE"
            if "STEEL" in name:
                return "STEEL"
            if "ALUM" in name:
                return "ALUMINUM"
            if mat and mat.get("E"):
                return material_type_from_E(mat["E"])
        E = self.member_E.get(m)
        if E:
            return material_type_from_E(E)
        return None

    def connectivity(self):
        conn = defaultdict(set)
        for m, (a, b) in self.members.items():
            conn[a].add(("M", m))
            conn[b].add(("M", m))
        for e, nodes in self.elements.items():
            for n in nodes:
                conn[n].add(("E", e))
        return conn


def material_type_from_E(E):
    if E is None:
        return None
    if 1.5e8 <= E <= 2.5e8:
        return "STEEL"
    if 1.0e7 <= E <= 6.0e7:
        return "CONCRETE"
    if 6.0e7 < E < 8.0e7:
        return "ALUMINUM"
    return None


def classify_load_type(lc):
    ty = (lc.get("type") or "").upper()
    t = (lc.get("title") or "").upper()
    kinds = {it[0] for it in lc["items"]}
    if "EQ" in kinds or ty.startswith("SEISMIC") or re.search(r"\b(EQ|EL|SEISMIC|EARTHQUAKE|E\.Q)(?=[\s+\-_()XYZ0-9]|$)", t):
        return "EQ"
    if "WL" in kinds or ty.startswith("WIND") or re.search(r"\b(WL|WIND)(?=[\s+\-_()XYZ0-9]|$)", t):
        return "WL"
    if ty.startswith("TEMP") or "TEMP" in t:
        return "TEMP"
    if ty.startswith("SNOW"):
        return "SNOW"
    if ty in ("LIVE", "ROOF LIVE", "REDUCIBLE") or ty.startswith("LIVE") or ty.startswith("ROOF") or re.search(r"\b(LL|LIVE|IMPOSED|IL|RLL|LLR)\b", t):
        return "LL"
    if ty.startswith("DEAD") or re.search(r"\b(DL|DEAD|SW|SELF\s*WEIGHT|SELF|SIDL|FINISH\w*|FF|WALL\w*|PARAPET|MASONRY)\b", t) or kinds == {"SW"}:
        return "DL"
    if ty.startswith("MASS"):
        return "MASS"
    return "OTHER"


def lateral_direction(lc, vertical="Y"):
    """Return (dir, sign) for EQ/WL cases using items first, then the title."""
    for it in lc["items"]:
        if it[0] in ("EQ", "WL"):
            d, f = it[1], it[2]
            return d, (1 if f >= 0 else -1)
    t = (lc.get("title") or "").upper()
    t2 = re.sub(r"SEISMIC|EARTHQUAKE|WIND|LOAD|DIR\w*|CASE|EQ|EL|WL|E\.Q\.?", " ", t)
    t2 = t2.replace("(", " ").replace(")", " ").replace("_", " ")
    lat = [d for d in "XYZ" if d != vertical]
    m = re.search(r"([+-])?\s*(%s)(?![A-Z])" % "|".join(lat), t2)
    if m:
        return m.group(2), (-1 if m.group(1) == "-" else 1)
    if re.search(r"NEG", t2):
        return None, -1
    return None, 1


def build_model(cmds):
    M = Model()
    len_u = (1.0, "METER")
    force_u = (1.0, "KN")
    cur_load = None
    cur_comb = None
    cur_mat = None
    group_kind = "MEMBER"
    joint_unit_set = False

    def addref(kind, ids, universe):
        for i in ids:
            if i not in universe:
                M.bad_refs[kind].add(i)

    for c in cmds:
        U, T = c.U, c.T
        if c.kind == "comment" or not T:
            continue
        sec = c.section
        if sec == "staad":
            if len(T) > 1:
                M.struct = T[1]
            continue
        if sec == "unit":
            M.units_seen = True
            len_u, force_u = parse_unit_tokens(T, len_u, force_u)
            continue
        if sec == "setting":
            if re.match(r"^INPUT\s+WIDTH\s+(\d+)", U):
                M.width = int(re.match(r"^INPUT\s+WIDTH\s+(\d+)", U).group(1))
            m = re.match(r"^SET\s+(Z|X)\s+UP", U)
            if m:
                M.vertical = m.group(1)
            continue
        if sec == "joints" and c.kind == "data":
            if T[0].startswith("REP"):
                M.warnings.append(f"line {c.line}: REPEAT/REPEAT ALL joint generation is not expanded by this tool; geometry checks may be incomplete.")
                continue
            if M.joint_len_unit is None:
                M.joint_len_unit = len_u
            nums = [num(t) for t in T if is_num(t)]
            f = len_u[0]
            if len(nums) == 3:
                nums = nums + [0.0]
            if len(nums) >= 4:
                j, x, y, z = int(nums[0]), nums[1], nums[2], nums[3]
                M.joints[j] = (x * f, y * f, z * f)
                M.joints_raw[j] = (x, y, z)
                if len(nums) >= 8:
                    j2, x2, y2, z2 = int(nums[4]), nums[5], nums[6], nums[7]
                    inc = int(nums[8]) if len(nums) >= 9 else 1
                    n = max((j2 - j) // max(inc, 1), 1)
                    for k in range(1, n + 1):
                        jj = j + k * inc
                        xx, yy, zz = x + (x2 - x) * k / n, y + (y2 - y) * k / n, z + (z2 - z) * k / n
                        M.joints[jj] = (xx * f, yy * f, zz * f)
                        M.joints_raw[jj] = (xx, yy, zz)
            continue
        if sec == "members" and c.kind == "data":
            if T[0].startswith("REP"):
                M.warnings.append(f"line {c.line}: REPEAT member generation is not expanded by this tool.")
                continue
            ints = [int(t) for t in T if is_int(t)]
            if len(ints) >= 3:
                m, a, b = ints[:3]
                M.members[m] = (a, b)
                if len(ints) >= 4:
                    m2 = ints[3]
                    minc = ints[4] if len(ints) >= 5 else 1
                    jinc = ints[5] if len(ints) >= 6 else 1
                    k = 1
                    while m + k * minc <= m2:
                        M.members[m + k * minc] = (a + k * jinc, b + k * jinc)
                        k += 1
            continue
        if sec == "elements" and c.kind == "data":
            ints = [int(t) for t in T if is_int(t)]
            if len(ints) >= 4:
                nodes = ints[1:5] if len(ints) >= 5 else ints[1:4]
                M.elements[ints[0]] = nodes
                if len(ints) > 5:
                    M.warnings.append(f"line {c.line}: element incidence generation not expanded.")
            continue
        if sec == "groups" and c.kind == "data":
            if T[0] in ("MEMBER", "JOINT", "ELEMENT", "GEOMETRY", "FLOOR", "SOLID"):
                group_kind = T[0]
                continue
            if T[0].startswith("_"):
                ids, _, _ = expand_list(T[1:])
                M.groups[T[0]] = ids
            continue
        if sec == "mprop":
            if c.kind == "header":
                if len(T) > 2:
                    M.prop_table = T[2]
                continue
            lt, spec = split_prop_spec(T)
            ids, has_all, unres = expand_list(lt, M.groups)
            if has_all:
                ids = set(M.members)
            info = {"spec": " ".join(spec), "cmd": c.idx, "kind": None}
            if spec:
                if spec[0] in ("TA", "TABLE"):
                    info["kind"] = "TABLE"
                    info["section"] = spec[-1] if len(spec) > 1 else ""
                    info["table_type"] = spec[1] if len(spec) > 1 else ""
                elif spec[0].startswith("PRI"):
                    info["kind"] = "PRIS"
                    for k in range(1, len(spec) - 1):
                        if spec[k] in ("YD", "ZD", "AX", "IX", "IY", "IZ", "YB", "ZB") and is_num(spec[k + 1]):
                            info[spec[k]] = num(spec[k + 1]) * len_u[0] ** {"YD": 1, "ZD": 1, "YB": 1, "ZB": 1, "AX": 2}.get(spec[k], 4)
                else:
                    info["kind"] = spec[0]
            for m in ids:
                M.member_prop[m] = info
            addref("property", ids, M.members)
            continue
        if sec == "material" and c.kind == "data":
            if T[0] == "ISOTROPIC" and len(T) > 1:
                cur_mat = T[1]
                M.materials[cur_mat] = {"type": None, "E": None}
            elif cur_mat:
                if T[0] == "E" and len(T) > 1 and is_num(T[1]):
                    M.materials[cur_mat]["E"] = num(T[1]) * force_u[0] / len_u[0] ** 2
                elif T[0] == "TYPE" and len(T) > 1:
                    M.materials[cur_mat]["type"] = T[1]
                elif T[0].startswith("DEN") and len(T) > 1 and is_num(T[1]):
                    M.materials[cur_mat]["density"] = num(T[1]) * force_u[0] / len_u[0] ** 3
                elif T[0] == "STRENGTH":
                    M.materials[cur_mat]["strength"] = " ".join(T[1:])
            continue
        if sec == "constants" and c.kind == "data":
            kw = T[0]
            k0 = trailing_list_span(T)
            lt = T[k0:] if k0 is not None else []
            ids, has_all, _ = expand_list(lt, M.groups)
            if has_all or (k0 is not None and T[k0 - 1] == "ALL" if k0 else False):
                ids = set(M.members)
            if kw.startswith("MAT") and len(T) > 1:
                for m in ids:
                    M.member_mat[m] = T[1]
                if T[1] not in M.materials:
                    M.materials.setdefault(T[1], {"type": None, "E": None, "builtin": True})
            elif kw == "E" and len(T) > 1:
                if is_num(T[1]):
                    E = num(T[1]) * force_u[0] / len_u[0] ** 2
                    for m in ids:
                        M.member_E[m] = E
                else:
                    for m in ids:
                        M.member_mat[m] = T[1]
                    M.materials.setdefault(T[1], {"type": None, "E": None, "builtin": True})
            elif kw == "BETA" and len(T) > 1:
                for m in ids:
                    M.member_beta[m] = T[1]
            addref("constants", ids, M.members)
            continue
        if sec == "supports" and c.kind == "data":
            lt, rest = leading_list(T)
            ids, has_all, _ = expand_list(lt, M.groups)
            for j in ids:
                M.supports[j] = " ".join(rest)
            addref("support", ids, M.joints)
            continue
        if sec == "releases" and c.kind == "data":
            lt, rest = leading_list(T)
            ids, _, _ = expand_list(lt, M.groups)
            ends = []
            dofs = set()
            for t in rest:
                if t.startswith("STA"):
                    ends = ["START"]
                elif t == "END":
                    ends = ["END"]
                elif t.startswith("BOT"):
                    ends = ["START", "END"]
                elif t in ("FX", "FY", "FZ", "MX", "MY", "MZ"):
                    dofs.add(t)
            for m in ids:
                for e in ends:
                    M.releases[m][e] |= dofs
            addref("release", ids, M.members)
            continue
        if sec == "truss" and c.kind == "data":
            ids, has_all, _ = expand_list(T, M.groups)
            M.truss |= ids
            addref("truss", ids, M.members)
            continue
        if sec == "define":
            M.define_blocks.append((c.idx, c.text.strip()))
            continue
        if sec == "load":
            if c.kind == "header" and c.sub is None:
                m = re.match(r"^LOAD(?:ING)?\s+(\d+)\s*(.*)$", c.text.strip(), re.I)
                n = int(m.group(1))
                rest = m.group(2)
                ty, title = None, rest
                mt = re.search(r"LOADTYPE\s+(.*?)(\s+(REDUCIBLE|NOTREDUCIBLE))?(\s+TITLE\s+(.*))?$", rest, re.I)
                if mt:
                    ty = mt.group(1).strip()
                    title = (mt.group(5) or "").strip()
                else:
                    mt2 = re.search(r"TITLE\s+(.*)$", rest, re.I)
                    if mt2:
                        title = mt2.group(1).strip()
                if n in M.loads or n in M.combs:
                    M.warnings.append(f"line {c.line}: load case number {n} is defined more than once.")
                    M.bad_refs["duplicate_load"].add(n)
                cur_load = {"n": n, "type": ty, "title": title, "items": [], "cmd": c.idx, "repeat": OrderedDict(), "line": c.line}
                M.loads[n] = cur_load
                cur_comb = None
                continue
            if cur_load is None:
                continue
            if c.kind == "header" and c.sub == "selfweight":
                d, f = None, -1.0
                for k, t in enumerate(T[1:], 1):
                    if t in ("X", "Y", "Z"):
                        d = t
                        if k + 1 < len(T) and is_num(T[k + 1]):
                            f = num(T[k + 1])
                        break
                cur_load["items"].append(("SW", d or M.vertical, f, c.idx))
                continue
            if c.kind == "header" and c.sub == "eq_load":
                d, f = None, 1.0
                for k, t in enumerate(T[2:], 2):
                    if t in ("X", "Y", "Z"):
                        d = t
                        if k + 1 < len(T) and is_num(T[k + 1]):
                            f = num(T[k + 1])
                        break
                cur_load["items"].append(("EQ", d, f, c.idx))
                continue
            if c.kind == "header" and c.sub == "wind_load":
                d, f = None, 1.0
                for k, t in enumerate(T[2:], 2):
                    if t in ("X", "Y", "Z"):
                        d = t
                        if k + 1 < len(T) and is_num(T[k + 1]):
                            f = num(T[k + 1])
                        break
                cur_load["items"].append(("WL", d, f, c.idx))
                continue
            if c.kind == "header":
                continue
            # data lines
            if c.sub == "repeat":
                vals = [t for t in T if is_num(t)]
                for k in range(0, len(vals) - 1, 2):
                    cur_load["repeat"][int(num(vals[k]))] = num(vals[k + 1])
            elif c.sub in ("member_load", "joint_load", "element_load"):
                lt, rest = leading_list(T)
                ids, has_all, _ = expand_list(lt, M.groups)
                kind = {"member_load": "ML", "joint_load": "JL", "element_load": "EL"}[c.sub]
                vals = {}
                ltype, ldir = None, None
                if kind == "ML" and rest:
                    ltype = rest[0]
                    ldir = rest[1] if len(rest) > 1 else None
                    nums = [num(t) for t in rest[2:] if is_num(t)]
                    vals = {"w": nums}
                elif kind == "JL":
                    for k in range(0, len(rest) - 1):
                        if rest[k] in ("FX", "FY", "FZ", "MX", "MY", "MZ") and is_num(rest[k + 1]):
                            vals[rest[k]] = num(rest[k + 1])
                elif kind == "EL" and rest:
                    ltype = rest[0]
                    ldir = rest[1] if len(rest) > 1 else None
                    nums = [num(t) for t in rest[2:] if is_num(t)]
                    vals = {"w": nums}
                cur_load["items"].append((kind, sorted(ids), ltype, ldir, vals, c.idx))
                if kind == "ML":
                    addref("member_load", ids, M.members)
                elif kind == "JL":
                    addref("joint_load", ids, M.joints)
            elif c.sub == "floor_load":
                fl = None
                d = M.vertical
                for k, t in enumerate(T):
                    if t in ("FLOAD", "LOAD") and k + 1 < len(T) and is_num(T[k + 1]):
                        fl = num(T[k + 1])
                    if t in ("GX", "GY", "GZ"):
                        d = t[1]
                cur_load["items"].append(("FL", d, fl, c.idx, c.text.strip()))
            continue
        if sec == "comb":
            if c.kind == "header":
                m = re.match(r"^LOAD\s+COMB\w*\s+(\d+)\s*(.*)$", c.text.strip(), re.I)
                n = int(m.group(1))
                title = m.group(2).strip()
                kind = "SRSS" if re.match(r"^SRSS\b", title.upper()) else "COMB"
                if re.match(r"^(SRSS|ABS|CQC)\b", title.upper()):
                    kind = title.split()[0].upper()
                if n in M.loads or n in M.combs:
                    M.warnings.append(f"line {c.line}: load case number {n} is defined more than once.")
                    M.bad_refs["duplicate_load"].add(n)
                cur_comb = {"n": n, "title": title, "factors": OrderedDict(), "cmd": c.idx, "kind": kind, "line": c.line}
                M.combs[n] = cur_comb
                cur_load = None
                continue
            if cur_comb is not None:
                vals = [t for t in T if is_num(t)]
                if len(vals) % 2 == 1 and len(vals) > 1:
                    pass
                for k in range(0, len(vals) - 1, 2):
                    cur_comb["factors"][int(num(vals[k]))] = num(vals[k + 1])
            continue
        if sec == "loadlist":
            ids, has_all, _ = expand_list(T[2:])
            M.load_lists.append((c.idx, ids, has_all))
            continue
        if sec == "analysis":
            kind = "LINEAR"
            if "PDELTA" in U or "P-DELTA" in U:
                kind = "PDELTA"
            elif "NONLIN" in U or "CABLE" in U:
                kind = "NONLINEAR"
            elif "BUCKL" in U:
                kind = "BUCKLING"
            elif "DIRECT" in U:
                kind = "DIRECT"
            elif "MODAL" in U or "CALCULATE" in U:
                kind = "MODAL"
            M.analysis.append((c.idx, c.text.strip(), kind))
            continue
        if sec in ("params", "cdesign") or sec == "design_cmd":
            if c.kind == "header" and sec == "cdesign":
                M.design_cmds.append((c.idx, c.text.strip(), "concrete_start"))
                continue
            if c.kind == "data" or sec == "design_cmd":
                if T[0] == "CODE":
                    M.codes.add(" ".join(T[1:]))
                if sec == "design_cmd" or re.match(r"^(DESIGN\s+(BEAM|COLUMN|SLAB|ELEM|SHEAR)|CHECK\s+CODE|SELECT|CONCRETE\s+TAKE)", U):
                    M.design_cmds.append((c.idx, c.text.strip(), "concrete" if sec == "cdesign" else "steel"))
                else:
                    M.params.append((c.idx, c.text.strip(), sec))
            continue
        if sec == "finish":
            M.finish = c.idx
            continue
    return M


# --------------------------------------------------------------------------- #
# Document (text <-> commands) with edit primitives
# --------------------------------------------------------------------------- #
class Doc:
    def __init__(self, text):
        self.cmds, self.groups = split_commands(text)
        self._gsize = defaultdict(int)
        for c in self.cmds:
            if c.group is not None:
                self._gsize[c.group] += 1
        classify(self.cmds)
        self.model = build_model(self.cmds)

    # -- emit ---------------------------------------------------------------
    def emit(self):
        width = max(60, min(self.model.width if self.model else 79, 120)) - 2
        out = []
        # a physical group is "clean" if its commands are contiguous & unchanged
        members_of = defaultdict(list)
        for pos, c in enumerate(self.cmds):
            if c.group is not None:
                members_of[c.group].append(pos)
        clean = {}
        for g, poss in members_of.items():
            ok = all(not self.cmds[p].dirty for p in poss) and poss == list(range(poss[0], poss[0] + len(poss)))
            # all commands that originally formed the group must still be present
            clean[g] = ok and len(poss) == self._orig_group_size(g)
        done = set()
        i = 0
        n = len(self.cmds)
        while i < n:
            c = self.cmds[i]
            if c.group is not None and clean.get(c.group):
                if c.group not in done:
                    out.extend(self.groups[c.group])
                    done.add(c.group)
                i += 1
                continue
            # commands that shared one physical line stay together ("1 0 0 0; 2 4 0 0;")
            if c.group is not None and len(self.groups[c.group]) == 1 and self._orig_group_size(c.group) > 1 \
                    and c.kind != "comment":
                run = [c]
                k = i + 1
                while k < n and self.cmds[k].group == c.group:
                    run.append(self.cmds[k])
                    k += 1
                indent = re.match(r"^\s*", self.groups[c.group][0]).group(0)
                line = indent
                for r in run:
                    piece = r.text.strip().rstrip(";") + ";"
                    if line.strip() and len(line) + 1 + len(piece) > width:
                        out.append(line)
                        line = indent
                    line = (line + " " + piece) if line.strip() else indent + piece
                if line.strip():
                    out.append(line)
                i = k
                continue
            out.extend(wrap_command(c.text, width))
            i += 1
        return "\n".join(out) + "\n"

    def _orig_group_size(self, g):
        return self._gsize[g]

    # -- edit primitives (caller must call reparse() after a batch) ----------
    def insert(self, pos, lines):
        new = [Cmd(l) for l in lines]
        self.cmds[pos:pos] = new
        return new

    def replace(self, pos, text):
        self.cmds[pos].text = text
        self.cmds[pos].dirty = True

    def delete(self, pos):
        c = self.cmds[pos]
        # mark siblings in the same physical group dirty so the group re-emits
        if c.group is not None:
            for o in self.cmds:
                if o.group == c.group:
                    o.dirty = True
        del self.cmds[pos]

    def reparse(self):
        text = self.emit()
        self.__init__(text)
        return self

    def find(self, pred, start=0):
        for i in range(start, len(self.cmds)):
            if pred(self.cmds[i]):
                return i
        return None

    def find_regex(self, rx, kinds=None, last=False):
        r = re.compile(rx, re.I)
        hits = [i for i, c in enumerate(self.cmds) if c.kind != "comment" and r.search(c.text) and (kinds is None or c.kind in kinds)]
        if not hits:
            return None
        return hits[-1] if last else hits[0]

    def section_span(self, section):
        """(header_pos, last_pos) of the first block of `section`."""
        h = None
        last = None
        for i, c in enumerate(self.cmds):
            if c.section == section and c.kind == "header" and h is None:
                h = i
                last = i
            elif h is not None:
                if c.section == section or (c.kind == "comment" and c.section == section):
                    last = i
                elif c.kind != "comment":
                    break
        return h, last


def wrap_command(text, width):
    """Wrap a long logical command with STAAD ' -' continuations."""
    t = text.rstrip()
    if t.lstrip().startswith("*") or len(t) <= width:
        return [t]
    words = t.split()
    lines, cur = [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > width - 2:
            lines.append(cur + " -")
            cur = w
        else:
            cur = (cur + " " + w) if cur else w
    if cur:
        lines.append(cur)
    return lines


# --------------------------------------------------------------------------- #
# List rewriting inside commands
# --------------------------------------------------------------------------- #
def _orig_tokens(text):
    return text.replace(",", " ").split()


def rewrite_cmd_list(cmd, fn, where):
    """
    Apply fn(set)->set to the member/joint list in a command.
    where: 'leading' | 'trailing' | 'prop' | 'after2' (LOAD LIST) | 'group'.
    Returns 'unchanged' | 'changed' | 'empty' (caller should delete) .
    """
    toks = _orig_tokens(cmd.text)
    up = [t.upper() for t in toks]
    if where == "prop":
        lt, _ = split_prop_spec(up)
        s, e = 0, len(lt)
    elif where == "leading":
        lt, _ = leading_list(up)
        s, e = 0, len(lt)
    elif where == "trailing":
        k = trailing_list_span(up)
        if k is None:
            return "unchanged"
        s, e = k, len(up)
    elif where == "after2":
        s, e = 2, len(up)
    elif where == "group":
        s, e = 1, len(up)
    else:
        raise ValueError(where)
    lst = up[s:e]
    if not lst or "ALL" in lst or any(t.startswith("_") for t in lst):
        return "unchanged"
    ids, _, _ = expand_list(lst)
    new = fn(set(ids))
    if new == ids:
        return "unchanged"
    if not new:
        return "empty"
    newtoks = toks[:s] + compress_list(new).split() + toks[e:]
    cmd.text = " ".join(newtoks)
    cmd.dirty = True
    return "changed"


MEMBER_LIST_SITES = [
    # (section, kind, sub, where)
    ("mprop", "data", None, "prop"),
    ("releases", "data", None, "leading"),
    ("truss", "data", None, "leading"),
    ("member_misc", "data", None, "leading"),
    ("constants", "data", None, "trailing"),
    ("params", "data", None, "trailing"),
    ("cdesign", "data", None, "trailing"),
    ("design_cmd", "data", None, "trailing"),
    ("load", "data", "member_load", "leading"),
]
JOINT_LIST_SITES = [
    ("supports", "data", None, "leading"),
    ("load", "data", "joint_load", "leading"),
]


def rewrite_lists(doc, fn, sites):
    """Apply fn to every member (or joint) list in the document."""
    to_delete = []
    for i, c in enumerate(doc.cmds):
        for sec, kind, sub, where in sites:
            if c.section == sec and c.kind == kind and (sub is None or c.sub == sub):
                r = rewrite_cmd_list(c, fn, where)
                if r == "empty":
                    to_delete.append(i)
                break
    for i in reversed(to_delete):
        doc.delete(i)
    return len(to_delete)
