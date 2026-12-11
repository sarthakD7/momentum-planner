"""
Apply corrections to a STAAD document.

Two sources of change:
  1. auto-fixes for findings flagged autofix=True by checks.py
  2. reviewer edits (edits.json) written by the peer-review agent after reading
     the design report and GA drawings.

Every change is logged as {"issue", "action", "detail"} for the review report,
and every inserted block is preceded by a "* PEER REVIEW <issue>:" comment so
the change is traceable inside the revised .std file.
"""
from __future__ import annotations

import re

from staad import (Cmd, Doc, JOINT_LIST_SITES, MEMBER_LIST_SITES, compress_list,
                   expand_list, fmt_num, rewrite_lists, split_prop_spec, num, is_num)

TAG = "* PEER REVIEW"


class Fixer:
    def __init__(self, text):
        self.doc = Doc(text)
        self.log = []

    @property
    def M(self):
        return self.doc.model

    def note(self, issue, action, detail):
        self.log.append({"issue": issue, "action": action, "detail": detail})

    def comment(self, issue, reason):
        reason = re.sub(r"\s+", " ", reason).strip()
        return f"{TAG} {issue}: {reason}"[:150]

    # ------------------------------------------------------------------ helpers
    def _ids(self, spec):
        if isinstance(spec, (list, tuple, set)):
            return set(int(x) for x in spec)
        if isinstance(spec, int):
            return {spec}
        ids, has_all, _ = expand_list(str(spec).upper().replace(",", " ").split(), self.M.groups)
        return ids

    def _insert_before_pos(self, pos, lines):
        self.doc.insert(pos, lines)
        self.doc.reparse()

    def _anchor_load_end(self):
        """Position just after the last load case / combination block (before analysis)."""
        an = self.doc.find(lambda c: c.section == "analysis")
        if an is not None:
            return an
        fin = self.doc.find(lambda c: c.section == "finish")
        return fin if fin is not None else len(self.doc.cmds)

    def _first_comb_pos(self):
        p = self.doc.find(lambda c: c.section == "comb" and c.kind == "header")
        return p if p is not None else self._anchor_load_end()

    def _regen_geometry(self, joints_raw, members):
        """Bring JOINT COORDINATES / MEMBER INCIDENCES in line with the given dicts,
        touching only the commands that define changed ids (comments and layout kept)."""
        def jline(j, p):
            return f"{j} {fmt_num(p[0])} {fmt_num(p[1])} {fmt_num(p[2])}"

        def mline(m, ab):
            return f"{m} {ab[0]} {ab[1]}"

        self._sync("joints", dict(self.M.joints_raw), joints_raw, jline, _joint_ids)
        self._sync("members", dict(self.M.members), members, mline, _member_ids)

    def _sync(self, section, cur, want, fmt_line, ids_of):
        d = self.doc
        if cur == want:
            return
        data = [i for i, c in enumerate(d.cmds) if c.section == section and c.kind == "data"]
        if not data:
            return
        last = data[-1]
        for i in reversed(data):
            c = d.cmds[i]
            ids = ids_of(c.T)
            if not ids:
                continue
            same = all(k in want and want[k] == cur.get(k) for k in ids)
            if same:
                continue
            keep = [k for k in ids if k in want]
            if len(ids) == 1 and keep:
                d.replace(i, fmt_line(keep[0], want[keep[0]]))
            else:  # deleted, or a generation command that must be expanded
                d.delete(i)
                if keep:
                    d.insert(i, [fmt_line(k, want[k]) for k in keep])
                    last += len(keep) - 1
                else:
                    last -= 1
        new = [k for k in sorted(want) if k not in cur]
        if new:
            d.insert(last + 1, [fmt_line(k, want[k]) for k in new])
        d.reparse()

    def _remap_elements(self, mapping):
        changed = False
        for c in self.doc.cmds:
            if c.section == "elements" and c.kind == "data":
                toks = c.text.split()
                new = [toks[0]] + [str(mapping.get(int(t), int(t))) if t.isdigit() else t for t in toks[1:5]] + toks[5:]
                if new != toks:
                    c.text = " ".join(new)
                    c.dirty = True
                    changed = True
        return changed

    # ---------------------------------------------------------------- auto-fixes
    def apply_auto(self, findings, skip=()):
        order = ["G01", "G02", "G03", "G09", "G07", "G04", "S03", "L03", "L02", "L07", "A03", "A01", "A07", "A04"]
        by_code = {}
        for fd in findings:
            if fd.get("autofix") and fd["id"] not in skip and fd["code"] not in skip:
                by_code.setdefault(fd["code"], []).append(fd)
        for code in order:
            for fd in by_code.get(code, []):
                fn = getattr(self, f"fix_{code}", None)
                if fn:
                    try:
                        fn(fd)
                        fd["status"] = "Resolved in revised model"
                    except Exception as e:  # keep going; report the failure
                        fd["status"] = f"Auto-fix failed: {e}"
                        self.note(fd["id"], "auto-fix failed", str(e))

    def fix_G01(self, fd):
        merges = {int(k): v for k, v in fd["data"]["merges"].items()}
        M = self.M
        joints_raw = {j: p for j, p in M.joints_raw.items() if j not in merges}
        members = {m: (merges.get(a, a), merges.get(b, b)) for m, (a, b) in M.members.items()}
        self._regen_geometry(joints_raw, members)
        self._remap_elements(merges)
        rewrite_lists(self.doc, lambda s: {merges.get(i, i) for i in s}, JOINT_LIST_SITES)
        self.doc.reparse()
        self.note(fd["id"], "Merged duplicate joints",
                  f"{len(merges)} duplicate joint(s) merged: " + ", ".join(f"{o}->{k}" for o, k in list(merges.items())[:40])
                  + ". Member incidences, supports and joint loads renumbered. Joint/member generation commands (if any) were expanded.")

    def _delete_members(self, ids, issue, why):
        ids = set(ids)
        M = self.M
        members = {m: ab for m, ab in M.members.items() if m not in ids}
        self._regen_geometry(dict(M.joints_raw), members)
        rewrite_lists(self.doc, lambda s: s - ids, MEMBER_LIST_SITES)
        self.doc.reparse()
        self.note(issue, "Deleted members", f"Members {compress_list(ids)} deleted ({why}); removed from property, constants, release, load and design lists.")

    def fix_G02(self, fd):
        self._delete_members(fd["data"]["members"], fd["id"], "zero length")

    def fix_G03(self, fd):
        self._delete_members(fd["data"]["members"], fd["id"], "duplicate of another member")

    def fix_G09(self, fd):
        self._delete_members(fd["data"]["members"], fd["id"], "overlaps existing members over its full length")

    def fix_G04(self, fd):
        ids = set(fd["data"]["joints"]) & set(self.M.joints)
        conn = self.M.connectivity()
        ids = {j for j in ids if j not in conn}
        if not ids:
            return
        joints_raw = {j: p for j, p in self.M.joints_raw.items() if j not in ids}
        self._regen_geometry(joints_raw, dict(self.M.members))
        rewrite_lists(self.doc, lambda s: s - ids, JOINT_LIST_SITES)
        self.doc.reparse()
        self.note(fd["id"], "Deleted orphan joints", f"Joints {compress_list(ids)} deleted (not connected to any member).")

    def fix_G07(self, fd):
        splits = {int(k): v for k, v in fd["data"]["splits"].items()}
        M = self.M
        blocked = []
        # guard: do not split members carrying concentrated/partial loads or releases
        for n, lc in M.loads.items():
            for it in lc["items"]:
                if it[0] == "ML" and (it[2] or "").upper()[:3] not in ("UNI", "UMO") and set(it[1]) & set(splits):
                    blocked += list(set(it[1]) & set(splits))
                if it[0] == "ML" and (it[2] or "").upper().startswith("UNI") and len(it[4].get("w", [])) > 1 and set(it[1]) & set(splits):
                    blocked += list(set(it[1]) & set(splits))
        for m in list(splits):
            r = M.releases.get(m)
            if r and (r["START"] or r["END"]):
                blocked.append(m)
        blocked = set(blocked)
        todo = {m: js for m, js in splits.items() if m not in blocked and m in M.members}
        if not todo:
            raise RuntimeError("members carry partial/concentrated loads or releases; split manually")
        nxt = max(M.members) + 1
        members = dict(M.members)
        newmap = {}
        for m, js in sorted(todo.items()):
            a, b = members[m]
            chain = [a] + js + [b]
            members[m] = (chain[0], chain[1])
            news = []
            for k in range(1, len(chain) - 1):
                members[nxt] = (chain[k], chain[k + 1])
                news.append(nxt)
                nxt += 1
            newmap[m] = news
        self._regen_geometry(dict(M.joints_raw), members)

        def add_new(s):
            out = set(s)
            for m, news in newmap.items():
                if m in s:
                    out |= set(news)
            return out
        rewrite_lists(self.doc, add_new, MEMBER_LIST_SITES)
        self.doc.reparse()
        det = "; ".join(f"member {m} split at joints {' '.join(map(str, todo[m]))} -> new members {compress_list(n)}" for m, n in newmap.items())
        self.note(fd["id"], "Split members at intermediate joints",
                  det + ". New members inherit property, material, beta, design parameters and uniform loads of the parent.")
        if blocked:
            fd["status_note"] = f"Members {compress_list(blocked)} not split automatically (releases or non-uniform loads): split manually."
            self.note(fd["id"], "Not auto-split", fd["status_note"])

    def fix_S03(self, fd):
        joints = fd["data"]["joints"]
        spec = fd["data"].get("spec") or "FIXED"
        h, last = self.doc.section_span("supports")
        line = f"{compress_list(joints)} {spec}"
        self.doc.insert(last + 1, [self.comment(fd["id"], "support added at foundation-level joint"), line])
        self.doc.reparse()
        self.note(fd["id"], "Added supports", f"'{line}' added (same fixity as the other foundation joints).")

    def fix_L03(self, fd):
        n = fd["data"]["case"]
        pos = self.doc.find(lambda c: c.section == "load" and c.sub == "selfweight" and
                            self._case_of(c.idx) == n)
        if pos is None:
            return
        v = self.M.vertical
        old = self.doc.cmds[pos].text
        self.doc.replace(pos, re.sub(r"(SELF\w*\s+%s\s+)([+]?)(\d)" % v, r"\g<1>-\3", old, flags=re.I))
        self.doc.reparse()
        self.note(fd["id"], "Corrected self-weight direction", f"Load {n}: '{old.strip()}' -> '{self.doc.cmds[pos].text.strip()}'.")

    def _case_of(self, idx):
        cur = None
        for c in self.doc.cmds[: idx + 1]:
            if c.section == "load" and c.kind == "header" and c.sub is None:
                cur = int(re.match(r"^\s*LOAD(?:ING)?\s+(\d+)", c.text, re.I).group(1))
            elif c.section == "comb" and c.kind == "header":
                cur = None
        return cur

    def fix_L02(self, fd):
        n = fd["data"]["case"]
        pos = self.doc.find(lambda c: c.section == "load" and c.kind == "header" and c.sub is None and
                            re.match(r"^\s*LOAD(?:ING)?\s+%d\b" % n, c.text, re.I))
        if pos is None:
            raise RuntimeError(f"load case {n} not found")
        v = self.M.vertical
        self.doc.insert(pos + 1, [self.comment(fd["id"], "self-weight added"), f"SELFWEIGHT {v} -1"])
        self.doc.reparse()
        self.note(fd["id"], "Added self-weight", f"'SELFWEIGHT {v} -1' added to load case {n} ({self.M.loads[n]['title']}).")

    def fix_L07(self, fd):
        missing = fd["data"]["missing"]
        M = self.M
        used = set(M.loads) | set(M.combs)
        start = max(used) + 1 if used else 101
        start = int((start + 99) // 100 * 100) + 1 if start < 1000 else start  # tidy numbering, e.g. 201
        pdelta = any(k in ("PDELTA", "NONLINEAR") for _, _, k in M.analysis)
        lines = [self.comment(fd["id"], "ultimate combinations added per IS 875 Pt5 / IS 456 Tbl 18 / IS 1893 cl 6.3.1.2")]
        n = start
        made = []
        for r in missing:
            while n in used:
                n += 1
            pairs = " ".join(f"{k} {fmt_num(v, 3)}" for k, v in r["factors"].items())
            if pdelta:
                lines += [f"LOAD {n} LOADTYPE None TITLE {r['label']}", "REPEAT LOAD", pairs]
            else:
                lines += [f"LOAD COMB {n} {r['label']}", pairs]
            made.append((n, r["label"]))
            used.add(n)
            n += 1
        pos = self._anchor_load_end()
        self.doc.insert(pos, lines)
        self.doc.reparse()
        kind = "REPEAT LOAD cases (P-Delta analysis)" if pdelta else "LOAD COMB"
        self.note(fd["id"], "Added load combinations",
                  f"{len(made)} {kind} added: " + "; ".join(f"{k} = {l}" for k, l in made))
        self.added_combos = [k for k, _ in made]

    def fix_A03(self, fd):
        done = []
        for n in fd["data"]["combs"]:
            pos = self.doc.find(lambda c: c.section == "comb" and c.kind == "header" and
                                re.match(r"^\s*LOAD\s+COMB\w*\s+%d\b" % n, c.text, re.I))
            if pos is None:
                continue
            title = re.sub(r"^\s*LOAD\s+COMB\w*\s+\d+\s*", "", self.doc.cmds[pos].text, flags=re.I).strip()
            self.doc.replace(pos, f"LOAD {n} LOADTYPE None TITLE {title or 'COMBINATION'}")
            self.doc.insert(pos + 1, ["REPEAT LOAD"])
            self.doc.insert(pos, [self.comment(fd["id"], "LOAD COMB converted to REPEAT LOAD for P-Delta")])
            self.doc.reparse()
            done.append(n)
        self.note(fd["id"], "Converted LOAD COMB to REPEAT LOAD", f"Combinations {compress_list(done)} now REPEAT LOAD cases so the P-Delta effect of the combined load is captured.")

    def fix_A01(self, fd):
        pos = self.doc.find(lambda c: c.section in ("params", "cdesign", "design_cmd", "print", "finish") and c.idx > max(
            [l["cmd"] for l in self.M.loads.values()] + [c2["cmd"] for c2 in self.M.combs.values()] + [0]))
        if pos is None:
            pos = len(self.doc.cmds)
        self.doc.insert(pos, [self.comment(fd["id"], "analysis command added"), "PERFORM ANALYSIS"])
        self.doc.reparse()
        self.note(fd["id"], "Added analysis command", "PERFORM ANALYSIS inserted after the load definitions.")

    def fix_A07(self, fd):
        M = self.M
        first = min([i for i, _, _ in M.design_cmds], default=None)
        if first is None:
            return
        # insert before the PARAMETER / START CONCRETE DESIGN header that owns the first design command
        pos = first
        while pos > 0 and self.doc.cmds[pos - 1].section in ("params", "cdesign", "design_cmd") or \
                (pos > 0 and self.doc.cmds[pos - 1].kind == "comment" and self.doc.cmds[pos - 1].section in ("params", "cdesign")):
            pos -= 1
        ult = sorted(set(M.combs) | {n for n, lc in M.loads.items() if lc["repeat"]})
        if not ult:
            return
        line = f"LOAD LIST {compress_list(ult)}"
        self.doc.insert(pos, [self.comment(fd["id"], "design restricted to ultimate combinations"), line])
        self.doc.reparse()
        self.note(fd["id"], "Added LOAD LIST before design", f"'{line}' inserted before the design commands.")

    def fix_A04(self, fd):
        self.doc.insert(len(self.doc.cmds), ["FINISH"])
        self.doc.reparse()
        self.note(fd["id"], "Added FINISH", "FINISH appended at the end of the file.")

    # ------------------------------------------------------------ reviewer edits
    def apply_edits(self, edits):
        for e in edits:
            op = e.get("op")
            issue = e.get("issue", "EDIT")
            reason = e.get("reason", "")
            fn = getattr(self, f"op_{op}", None)
            if fn is None:
                self.note(issue, "edit skipped", f"unknown op '{op}'")
                continue
            try:
                fn(e, issue, reason)
            except Exception as ex:
                self.note(issue, f"edit '{op}' FAILED", str(ex))

    def op_set_member_property(self, e, issue, reason):
        ids = self._ids(e["members"]) & set(self.M.members)
        if not ids:
            raise RuntimeError("no valid members")
        rewrite_lists(self.doc, lambda s: s - ids, [("mprop", "data", None, "prop")])
        self.doc.reparse()
        h, last = self.doc.section_span("mprop")
        if h is None:
            pos = self.doc.find(lambda c: c.section in ("constants", "supports"))
            self.doc.insert(pos, ["MEMBER PROPERTY", self.comment(issue, reason or "section revised"), f"{compress_list(ids)} {e['spec']}"])
        else:
            self.doc.insert(last + 1, [self.comment(issue, reason or "section revised"), f"{compress_list(ids)} {e['spec']}"])
        self.doc.reparse()
        self.note(issue, "Section property revised", f"Members {compress_list(ids)}: {e['spec']}. {reason}")

    def op_set_support(self, e, issue, reason):
        ids = self._ids(e["joints"])
        rewrite_lists(self.doc, lambda s: s - ids, [("supports", "data", None, "leading")])
        self.doc.reparse()
        h, last = self.doc.section_span("supports")
        if h is None:
            raise RuntimeError("SUPPORTS block not found")
        self.doc.insert(last + 1, [self.comment(issue, reason or "support revised"), f"{compress_list(ids)} {e['spec']}"])
        self.doc.reparse()
        self.note(issue, "Support condition revised", f"Joints {compress_list(ids)}: {e['spec']}. {reason}")

    def op_remove_support(self, e, issue, reason):
        ids = self._ids(e["joints"])
        rewrite_lists(self.doc, lambda s: s - ids, [("supports", "data", None, "leading")])
        self.doc.reparse()
        self.note(issue, "Support removed", f"Joints {compress_list(ids)}. {reason}")

    def op_set_material(self, e, issue, reason):
        ids = self._ids(e["members"])
        h, last = self.doc.section_span("constants")
        if h is None:
            raise RuntimeError("CONSTANTS block not found")
        self.doc.insert(last + 1, [self.comment(issue, reason or "material revised"), f"MATERIAL {e['material']} MEMB {compress_list(ids)}"])
        self.doc.reparse()
        self.note(issue, "Material revised", f"Members {compress_list(ids)}: MATERIAL {e['material']}. {reason}")

    def op_set_beta(self, e, issue, reason):
        ids = self._ids(e["members"])
        h, last = self.doc.section_span("constants")
        self.doc.insert(last + 1, [self.comment(issue, reason or "orientation revised"), f"BETA {e['angle']} MEMB {compress_list(ids)}"])
        self.doc.reparse()
        self.note(issue, "Member orientation (BETA) revised", f"Members {compress_list(ids)}: BETA {e['angle']}. {reason}")

    def op_remove_release(self, e, issue, reason):
        ids = self._ids(e["members"])
        n = rewrite_lists(self.doc, lambda s: s - ids, [("releases", "data", None, "leading"), ("truss", "data", None, "leading")])
        self.doc.reparse()
        self.note(issue, "Member releases removed", f"Members {compress_list(ids)} made continuous. {reason}")

    def op_add_release(self, e, issue, reason):
        ids = self._ids(e["members"])
        h, last = self.doc.section_span("releases")
        line = f"{compress_list(ids)} {e['spec']}"
        if h is None:
            pos = self.doc.find(lambda c: c.section in ("load", "define", "comb", "analysis", "finish"))
            self.doc.insert(pos, ["MEMBER RELEASE", self.comment(issue, reason), line])
        else:
            self.doc.insert(last + 1, [self.comment(issue, reason), line])
        self.doc.reparse()
        self.note(issue, "Member release added", f"{line}. {reason}")

    def op_add_joint(self, e, issue, reason):
        M = self.M
        jid = int(e.get("id") or max(M.joints) + 1)
        f = M.joint_len_unit[0] if M.joint_len_unit else 1.0
        x, y, z = e["coords"]
        if e.get("units", "file") == "m":
            x, y, z = x / f, y / f, z / f
        raw = dict(M.joints_raw)
        raw[jid] = (x, y, z)
        self._regen_geometry(raw, dict(M.members))
        self.note(issue, "Joint added", f"Joint {jid} at ({fmt_num(x)}, {fmt_num(y)}, {fmt_num(z)}). {reason}")

    def op_add_member(self, e, issue, reason):
        M = self.M
        mid = int(e.get("id") or max(M.members) + 1)
        mem = dict(M.members)
        mem[mid] = tuple(int(j) for j in e["joints"])
        self._regen_geometry(dict(M.joints_raw), mem)
        self.note(issue, "Member added", f"Member {mid} between joints {e['joints'][0]}-{e['joints'][1]}. {reason}")
        if e.get("spec"):
            self.op_set_member_property({"members": [mid], "spec": e["spec"]}, issue, reason)
        if e.get("material"):
            self.op_set_material({"members": [mid], "material": e["material"]}, issue, reason)

    def op_delete_members(self, e, issue, reason):
        self._delete_members(self._ids(e["members"]), issue, reason or "reviewer decision")

    def op_add_load_case(self, e, issue, reason):
        lines = [self.comment(issue, reason or "load case added")] + e["text"].strip().splitlines()
        self.doc.insert(self._first_comb_pos(), lines)
        self.doc.reparse()
        self.note(issue, "Load case added", e["text"].strip().splitlines()[0] + f". {reason}")

    def op_add_load_combination(self, e, issue, reason):
        n = int(e["number"])
        pairs = " ".join(f"{k} {fmt_num(float(v), 3)}" for k, v in e["factors"].items())
        lines = [self.comment(issue, reason or "combination added"), f"LOAD COMB {n} {e.get('title', '')}".rstrip(), pairs]
        self.doc.insert(self._anchor_load_end(), lines)
        self.doc.reparse()
        self.note(issue, "Load combination added", f"LOAD COMB {n} {e.get('title', '')}: {pairs}. {reason}")

    def op_replace_text(self, e, issue, reason):
        rx = re.compile(e["find"], re.I)
        count = 0
        limit = e.get("count", 0)
        within = e.get("section")
        for c in self.doc.cmds:
            if c.kind == "comment":
                continue
            if within and c.section != within:
                continue
            if rx.search(c.text):
                new = rx.sub(e["replace"], c.text)
                if new != c.text:
                    before = c.text.strip()
                    c.text = new
                    c.dirty = True
                    count += 1
                    if count <= 5:
                        self.note(issue, "Text revised", f"'{before}' -> '{new.strip()}'. {reason}")
                    if limit and count >= limit:
                        break
        if count == 0:
            raise RuntimeError(f"pattern {e['find']!r} not found")
        if count > 5:
            self.note(issue, "Text revised", f"... {count} commands changed in total.")
        self.doc.reparse()

    def _anchor(self, e):
        pos = self.doc.find_regex(e["anchor"], last=e.get("last", False))
        if pos is None:
            raise RuntimeError(f"anchor {e['anchor']!r} not found")
        return pos

    def op_insert_before(self, e, issue, reason):
        pos = self._anchor(e)
        lines = [self.comment(issue, reason or "added")] + e["text"].strip().splitlines()
        self.doc.insert(pos, lines)
        self.doc.reparse()
        self.note(issue, "Commands inserted", f"Before '{e['anchor']}': " + " / ".join(e["text"].strip().splitlines()[:6]) + f". {reason}")

    def op_insert_after(self, e, issue, reason):
        pos = self._anchor(e)
        lines = [self.comment(issue, reason or "added")] + e["text"].strip().splitlines()
        self.doc.insert(pos + 1, lines)
        self.doc.reparse()
        self.note(issue, "Commands inserted", f"After '{e['anchor']}': " + " / ".join(e["text"].strip().splitlines()[:6]) + f". {reason}")

    def op_delete_command(self, e, issue, reason):
        rx = re.compile(e["match"], re.I)
        hits = [i for i, c in enumerate(self.doc.cmds) if c.kind != "comment" and rx.search(c.text)]
        if not hits:
            raise RuntimeError(f"{e['match']!r} not found")
        if not e.get("all"):
            hits = hits[:1]
        texts = [self.doc.cmds[i].text.strip() for i in hits]
        for i in reversed(hits):
            self.doc.delete(i)
        self.doc.reparse()
        self.note(issue, "Commands deleted", "; ".join(texts[:5]) + f". {reason}")

    def op_add_design_block(self, e, issue, reason):
        pos = self.doc.find(lambda c: c.section == "finish")
        if pos is None:
            pos = len(self.doc.cmds)
        lines = [self.comment(issue, reason or "design block added")] + e["text"].strip().splitlines()
        self.doc.insert(pos, lines)
        self.doc.reparse()
        self.note(issue, "Design commands added", " / ".join(e["text"].strip().splitlines()[:8]) + f". {reason}")

    # ------------------------------------------------------------------ header
    def stamp(self, project, summary_lines):
        pos = self.doc.find(lambda c: c.section == "job_end")
        if pos is None:
            pos = self.doc.find(lambda c: c.section == "staad")
        pos = (pos + 1) if pos is not None else 0
        lines = ["*" * 70,
                 f"* REVISED BY PEER REVIEW - {project}"[:78],
                 "* Changes are marked with '* PEER REVIEW <issue-id>:' comments.",
                 "* See Peer_Review_Report for the list of issues and resolutions."]
        lines += [f"*   {s}"[:78] for s in summary_lines[:15]]
        lines.append("*" * 70)
        self.doc.insert(pos, lines)
        self.doc.reparse()

    def text(self):
        return self.doc.emit()


def _pack(items, width):
    """Pack 'a;' items into lines no wider than width."""
    lines, cur = [], ""
    for it in items:
        if cur and len(cur) + 1 + len(it) > width:
            lines.append(cur)
            cur = it
        else:
            cur = f"{cur} {it}" if cur else it
    if cur:
        lines.append(cur)
    return lines


def _joint_ids(T):
    from staad import is_num, num
    nums = [num(t) for t in T if is_num(t)]
    if len(nums) >= 8:
        j, j2 = int(nums[0]), int(nums[4])
        inc = int(nums[8]) if len(nums) >= 9 else 1
        return list(range(j, j2 + 1, max(inc, 1)))
    if len(nums) >= 3:
        return [int(nums[0])]
    return []


def _member_ids(T):
    from staad import is_int
    ints = [int(t) for t in T if is_int(t)]
    if len(ints) >= 4:
        minc = ints[4] if len(ints) >= 5 else 1
        return list(range(ints[0], ints[3] + 1, max(minc, 1)))
    if len(ints) >= 3:
        return [ints[0]]
    return []
