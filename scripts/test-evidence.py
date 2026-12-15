"""Regression tests for sentence boundaries, role-preserving numbers and review handoffs."""
import copy
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest

S = Path(__file__).resolve().parents[1] / ".claude/skills/audit/scripts"
audit = runpy.run_path(str(S / "audit-evidence.py"))
claim = runpy.run_path(str(S / "audit-claim-ledger.py"))
method = runpy.run_path(str(S / "audit-method-ledger.py"))
number = runpy.run_path(str(S / "audit-number-ledger.py"))
from awt_quantities import compare, occurs
from awt_sentences import sentences


class Segmentation(unittest.TestCase):
    def test_swaps(self):
        for end in (".", "。", "！", "？"):
            for sep in (" ", "\n", "\n\n"):
                for lead in ("系统", "2", "“示例”", "caption", "Text", r"\par "):
                    s = "甲" + r" \cite{X}" + end + sep + lead + "乙" + r"\cite{Y}" + end
                    with self.subTest(text=s):
                        self.assertEqual([ks for _, ks in claim["split_cited"](s)], [["X"], ["Y"]])

    def test_no_space_and_multiple_citations(self):
        s = r"观测来自\cite{aa,bb}。对照来自\citep[表2]{cc}。"
        self.assertEqual([x[1] for x in claim["split_cited"](s)], [["aa", "bb"], ["cc"]])

    def test_postposed_cite(self):
        s = r"第一句。 \cite{q}. 第二句。 \cite{k}."
        self.assertEqual([x[1] for x in claim["split_cited"](s)], [["q"], ["k"]])

    def test_leading_citation_not_postposed(self):
        self.assertEqual(claim["split_all"](r"First. \cite{data} shows this.")[0], ("First.", []))

    def test_decimals_abbreviations_math(self):
        s = r"Fig. 2 reports 3.14, e.g. after $x. y$ and Eq. 4. 次句。"
        self.assertEqual(len(list(sentences(s))), 2)

    def test_cjk_method_including_headings(self):
        s = r"\section{数据}只使用甲地样本。分组后盲评。"
        self.assertEqual(method["split_sentences"](s), ["只使用甲地样本。", "分组后盲评。"])

    def test_cjk_numbers(self):
        self.assertEqual(number["numeric_values"]("下降−2.3个百分点，共80人。"), {"-2.3", "80"})
        self.assertEqual(number["numeric_values"]("id80 v2"), set())

    def test_numeric_scope_is_local(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "sample.md").write_text("完成率为60%。仅结课者参加满意度调查。", encoding="utf8")
            self.assertEqual(number["sentences"](root)[0][1], "完成率为60%。")

    def test_numeric_roles_and_units(self):
        for a, b in [("90/150", "60%"), ("2/3", "66.7%"), ("350毫秒", "0.35秒"),
                     ("150人中的90人", "90/150"), ("1.2 kg", "1200 g")]:
            self.assertIsNone(compare(a, b))
        for a, b in [("1/0", "0%"), ("90/150", "150/90"), ("2/3", "66.6%"),
                     ("48/100", "60%"), ("2%", "2个百分点"), ("3 mm", "3 ms"),
                     ("1 h", "1 s"), ("1/2", "2/4"), ("-1.1 s", "1.1 s")]:
            self.assertIsNotNone(compare(a, b))
        for token, text in [("4%", "14%"), ("2 s", "-2 s"), ("2 m", "2 ms")]:
            self.assertFalse(occurs(token, text))


class Reconciliation(unittest.TestCase):
    def setUp(self):
        self.q = {"id": "c", "claim": "本期通过率为60%。", "cites": ["ref"],
                  "records": {"ref": "本期通过90/150。", "old": "以往50/150。"}}
        self.a = {"id": "c", "all": "S", "cited": "S", "pro": ["ref"], "con": [],
                  "reason": "数据相符。", "caption": "本期通过率为60%。"}
        self.source = {"items": [self.q]}
        self.primary = {"items": [self.a], "reviewer": "writer", "run_id": "a",
                        "source_sha256": audit["signature"](self.source)}
        self.second = dict(copy.deepcopy(self.primary), reviewer="reader", run_id="b")
        self.review = {"primary_sha256": audit["signature"](self.primary), "reviewer": "reader",
                       "run_id": "c", "items": [{"id": "c", "reason_ok": True, "caption_ok": True}]}

    def kinds(self, **extra):
        self.primary["source_sha256"] = audit["signature"](self.source)
        output = audit["reconcile"](self.source, self.primary, **extra)
        return {x["kind"] for x in output["items"][0]["issues"]}

    def test_two_readers(self):
        self.assertFalse(self.kinds(independent=self.second, review=self.review))
        self.second["items"][0].update(all="U", cited="U", pro=[])
        self.assertIn("reader-disagreement", self.kinds(independent=self.second))
        self.review["items"][0].update(caption_ok=False, why="missing condition")
        self.assertIn("review-caption", self.kinds(review=self.review))

    def test_stale_source(self):
        self.q["claim"] = "edited"
        with self.assertRaises(ValueError):
            audit["reconcile"](self.source, self.primary)

    def test_stale_review(self):
        self.a["caption"] = "edited"
        with self.assertRaises(ValueError):
            self.kinds(review=self.review)

    def test_no_self_review(self):
        for k in ("reviewer", "run_id"):
            duplicate = dict(self.second, **{k: self.primary[k]})
            with self.assertRaises(ValueError):
                self.kinds(independent=duplicate)

    def test_wrong_id_and_duplicates(self):
        for items in ([], [self.a, self.a], [dict(self.a, id="unknown")], [dict(self.a, pro=["ref", "ref"])]):
            with self.assertRaises(ValueError):
                audit["reconcile"](self.source, dict(self.primary, items=items))

    def test_derived_verdict(self):
        self.a.update(pro=[], con=["ref"])
        self.assertEqual(self.kinds(), {"decision-vs-evidence", "decision-vs-citations"})

    def test_wrong_version(self):
        self.q["eligible"] = ["old"]
        self.assertIn("evidence-outside-scope", self.kinds())

    def test_unlisted_key(self):
        self.q["cites"] = ["old"]
        self.a.update(cited="U", reason="所引 ref 表明原文如此。")
        self.assertIn("check-citation-wording", self.kinds())
        self.a.update(reason="作者未引用ref。")
        self.assertFalse(self.kinds())

    def test_inverted_subset(self):
        self.a.update(caption="90人中的150人通过。")
        self.assertIn("impossible-subset", self.kinds())
        self.a.update(caption="90人中有150人次的访问记录。")
        self.assertFalse(self.kinds())

    def test_prose_refutes_result(self):
        self.a.update(reason="记录直接反驳主张。")
        self.assertIn("check-verdict-wording", self.kinds())
        self.a.update(reason="不能直接反驳主张。")
        self.assertFalse(self.kinds())

    def test_percent_changed_and_comparative(self):
        self.a["caption"] = "审核后通过率为48%。"
        self.assertIn("check-percentage-wording", self.kinds())
        self.q["claim"] = "本期通过率为60%以下。"
        self.assertFalse(self.kinds())

    def test_source_link_changes(self):
        self.q["records"]["ref"] = "observed rate"
        self.a["caption"] = "结果显示，90人中有150人通过。"
        self.assertIn("impossible-subset", self.kinds())
        self.a["caption"] = "结果显示1,090人中有150人通过。"
        self.assertFalse(self.kinds())

    def test_added_causality_and_denials(self):
        for sentence in ["新课程导致升幅。", "The gain was caused by tutoring."]:
            self.a["caption"] = sentence
            self.assertIn("check-added-causality", self.kinds())
        for sentence in ["不能归因于自习。", "No evidence was available. We cannot say it was caused by tutoring."]:
            self.a["caption"] = sentence
            self.assertFalse(self.kinds())
        self.a["caption"] = "各分组均达到60%。"
        self.assertIn("check-added-subgroups", self.kinds())

    def test_explicit_binding(self):
        q = {"source": "ref", "original": "90/150", "reported": "60%", "scope": "本期"}
        self.q.update(quantities=[q])
        self.assertFalse(self.kinds())
        self.a["caption"] = "本期通过率为50%。"
        self.assertIn("quantity-not-linked", self.kinds())
        q["reported"] = "50%"
        self.assertIn("percentage-mismatch", self.kinds())
        self.a["caption"] = "通过率为50%。"
        self.assertIn("quantity-scope-missing", self.kinds())


class CommandLine(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def write(self, name, text):
        (self.dir / name).write_text(text, encoding="utf-8")

    def invoke(self, script, *args):
        return subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(S / script), *args],
                              cwd=self.dir, capture_output=True, encoding="utf8", timeout=30)

    def test_export_and_ambiguous_binding(self):
        self.write("p.tex", r"原稿曾首发\cite{x}。其他说明\cite{b}。")
        self.write("source.txt", "档案记录")
        self.write("l.tsv", "claim\tcite_key\tsnippet\tsource_file\tlevel\n"
                   "原稿曾首发\tx\t档案记录\tsource.txt\tfulltext\n")
        args = ("audit-claim-ledger.py", "--ledger", "l.tsv", "--json")
        p = self.invoke(*args, "--evidence-out", "out.json")
        self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
        data = audit["load"](self.dir / "out.json")
        self.assertEqual(data["items"][0]["cites"], ["x"])
        self.assertEqual(self.invoke(*args, "--evidence-out", "out.json").returncode, 2)
        self.write("p.tex", r"原稿曾首发\cite{x}。原稿曾首发\cite{b}。")
        p = self.invoke(*args)
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn("ambiguous-claim-binding", p.stdout)

    def test_uncovered_method(self):
        self.write("paper.tex", "先在试点录音。作者另行调整分组。")
        self.write("notes.txt", "memo")
        self.write("m.tsv", "id\tloc\tsentence\tclaim_type\tpointer\tevidence\tverdict\tnote\tchecked\n"
                   "a\tpaper.tex\t先在试点录音。\tmethod\tnotes.txt:1\tmemo\tmatch\tok\tdone\n")
        p = self.invoke("audit-method-ledger.py", "--base-dir", ".", "--ledger", "m.tsv", "--full", "paper.tex", "--json")
        self.assertEqual(p.returncode, 1, p.stderr + p.stdout)
        self.assertIn("unledgered", p.stdout)
        self.assertIn("作者另行调整分组", p.stdout)

    def test_gate_uses_git_paths_for_nested_manuscript(self):
        folder = self.dir / "sections"
        folder.mkdir()
        self.write("sections/p.tex", r"原稿结论\cite{x}。")
        for command in [["init", "-q"], ["add", "sections/p.tex"],
                        ["-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "test"]]:
            subprocess.run(["git", *command], check=True, cwd=self.dir, capture_output=True)
        self.assertEqual(claim["sentences_at_ref"](self.dir, "HEAD"), {r"原稿结论\cite{x}。"})

    def test_missing_review(self):
        self.write("b.json", '{"items":[{"id":"c","claim":"A","records":{"a":"B"},"cites":["a"]}]}')
        p = self.invoke("audit-evidence.py", "--bundle", "b.json", "--require-both", "--primary", "absent")
        self.assertEqual(p.returncode, 2)
        self.assertEqual(json.loads(p.stdout)["status"], "not-checked")


class MeasurementGuards(unittest.TestCase):
    def test_attached(self):
        for unit in ("ms", "s", "fps", "GB", "m", "μs", "µm", "kg", "GHz", "m/s", "°C"):
            for gap in ("", " ", "\u202f"):
                for prefix in ("", "耗时为"):
                    line = prefix + "−18.0" + gap + unit + "。"
                    self.assertEqual(number["numeric_values"](line), {"-18.0"}, line)
        self.assertEqual(number["numeric_values"]("6.0m 1,205kg +1.2e-3ms 55fps 24GB。"),
                         {"6.0", "1,205", "1.2e-3", "55", "24"})

    def test_identifiers(self):
        for t in ("abc18ms", "v1.2m", "18msfoo", "18ms2", "18m_s", "18m/s2", "18msβ", "0xFF", "18GBytes"):
            self.assertFalse(number["numeric_values"](t), t)
        for t in ("-18ms", "−18ms", "118ms", "18msfoo", "18ms2", "18ms/s"):
            self.assertFalse(number["has_locator"](t, "18ms", number["NUMBER"]), t)

    def test_csv_boundaries(self):
        self.assertEqual(number["numeric_values"]('20,340ms,"1,234ms",6.0m', number["CSV_NUMBER"]),
                         {"20", "340", "1,234", "6.0"})

    def test_units(self):
        for val in ["18s", "−18ms", "118ms", "18.5ms", "18ms2", "18ms/s", "18ms 18s", "18MS"]:
            self.assertFalse(number["carries_unit"](val, number["NUMBER"], "18", "ms", every=True), val)
        self.assertFalse(number["carries_unit"]("18MW", number["NUMBER"], "18", "mW"))

    def test_paired(self):
        rows = [{"scope": "甲组120fps"}, {"scope": "乙组120fps"}]
        lines = [("a", "甲组120fps。"), ("a", "乙组120fps。")]
        self.assertTrue(number["paired"](rows, lines, "120"))
        for other in (lines[:1], lines * 2, lines[:1] * 2, lines + [("a", "额外120fps")],
                      [("a", "甲组120fps 和乙组120fps"), ("a", "乙组120fps")]):
            self.assertFalse(number["paired"](rows, other, "120"))
        rows[0]["copies"] = "1"
        self.assertFalse(number["paired"](rows, lines, "120"))


class ContextGuards(unittest.TestCase):
    def setUp(self):
        import hashlib
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.file = self.root / "a.txt"
        self.text = ("\ufeffTitle: 中🙂文\r\n--- Table 2 ---\r\nA1=type | B1=mean (ms)\r\n"
                     "Units: ms\r\nA2=control | B2=15\r\nThe signal is 18 ms.\r\nOnly a simulation.\r\n")
        self.file.write_bytes(self.text.encode("utf8"))
        self.digest = hashlib.sha256(self.file.read_bytes()).hexdigest()
        self.row = {"source_file": self.file.name, "snippet": "the signal is 18 ms."}

    def locate(self, **extra):
        from awt_context import locate
        return locate(self.root, dict(self.row, **extra), {})

    def test_verbatim(self):
        a = self.locate()
        i, j = a["span"]
        self.assertEqual(a["status"], "initial-article")
        self.assertEqual(self.text[i:j], "The signal is 18 ms.")
        self.assertEqual(a["quote"], self.text[i:j])
        self.assertEqual(a["line_range"], [6, 6])
        self.assertEqual(a["sha256"], self.digest)
        self.assertEqual([a[k]["line"] for k in ("title", "section", "header", "units")], [1, 2, 3, 4])
        u, v = a["window_span"]
        self.assertEqual(a["before"] + a["quote"] + a["after"], self.text[u:v])
        self.assertIn("Only a simulation", a["after"])

    def test_stale_and_ambiguous(self):
        self.file.write_bytes(self.file.read_bytes() * 2)
        self.assertEqual(self.locate()["status"], "ambiguous")
        self.assertEqual(self.locate(source_sha256=self.digest)["status"], "stale-source")
        digest = self.locate()["sha256"]
        pos = str(self.text.index("The") + len(self.text))
        self.assertEqual(self.locate(source_start=pos)["status"], "hash-required")
        self.assertEqual(self.locate(source_start=pos, source_sha256=digest)["line_range"], [13, 13])
        for wrong in ("-1", "0", "99999999", "3.2"):
            self.assertNotIn("quote", self.locate(source_start=wrong, source_sha256=digest))

    def test_no_approximate_match(self):
        for draft in ("The signal is 18 MS.", "18 mS", "The SIGNAL", "The signal is −18 ms.", " ", "the signal is 19 ms."):
            self.assertNotIn("quote", self.locate(snippet=draft))
        self.assertEqual(self.locate(snippet="The signal")["status"], "literal")

    def test_outside_and_missing(self):
        for name in (str(self.file), "../x", "absent.txt"):
            self.assertNotIn("quote", self.locate(source_file=name))
        self.file.write_bytes(b"\xff")
        self.assertEqual(self.locate()["status"], "unavailable")

    def test_clipped_window(self):
        self.file.write_bytes(("前" * 5000 + "signal" + "后" * 2000).encode())
        a = self.locate(snippet="signal")
        self.assertTrue(a["window_clipped"])
        self.assertEqual((len(a["before"]), len(a["after"])), (500, 500))

    def call(self, name, *args):
        return subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(S / name), *args],
                              cwd=self.root, capture_output=True, encoding="utf8", timeout=30)

    def test_unit_cli(self):
        (self.root / "numbers.tsv").write_text(
            "printed\tin_artifact\tscope\tartifact\tlocator\tunit\n18\t18\t-\ta.txt\t18 ms\tms\n", "utf-8")
        for report, expected in (("18ms", 0), ("18 ms", 0), ("18s", 1), ("−18ms", 1), ("118ms", 1), ("18MB", 1)):
            (self.root / "main.tex").write_text("耗时为" + report + "。另有22组和33组。", "utf-8")
            p = self.call("audit-number-ledger.py", "--ledger", "numbers.tsv", "--compact", "--json")
            self.assertEqual(p.returncode, expected, p.stderr)
            x = json.loads(p.stdout)
            self.assertEqual(len(x["coverage_groups"]), 1)
            self.assertEqual(len(x["coverage_groups"][0]["numbers"]), x["unledgered_count"])
            self.assertEqual(x["unledgered_count"], sum(f.get("prompt", False) for f in x["findings"]))
            if report == "18s":
                self.assertIn("unit-mismatch", {f["kind"] for f in x["findings"]})

    def test_context_cli(self):
        (self.root / "main.tex").write_text(r"Data \cite{k}.", "utf-8")
        f = self.root / "ledger.tsv"
        header = "claim\tcite_key\tsnippet\tsource_file\tlevel\tversion\n"
        row = "Data\tk\tthe signal is 18 ms.\ta.txt\tfulltext\t"
        f.write_text(header + row + "v1\n", "utf-8")
        args = ("audit-claim-ledger.py", "--ledger", "ledger.tsv", "--source-context", "--json", "--evidence-out")
        p = self.call(*args, "out.json")
        self.assertEqual(p.returncode, 0, p.stderr)
        out = self.root / "out.json"
        data = json.loads(out.read_text("utf8"))
        self.assertEqual(data["items"][0]["records"]["k"], "The signal is 18 ms.")
        self.assertEqual(data["items"][0]["origins"]["k"][0]["context"]["draft"], self.row["snippet"])
        self.assertEqual(self.call(*args, "out.json").returncode, 2)
        f.write_text(header + row + "v1\n" + row + "v2\n", "utf-8")
        self.assertEqual(self.call(*args, "versions.json").returncode, 2)
        self.assertFalse((self.root / "versions.json").exists())
        f.write_text(header + row.replace("18 ms", "18 MW") + "v1\n", "utf-8")
        self.assertEqual(self.call(*args, "bad.json").returncode, 1)
        bad = json.loads((self.root / "bad.json").read_text("utf-8"))
        self.assertIn("source-location-unresolved", bad["open_ledger_issues"])


class NumericAnchors(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.prose = self.root / "main.md"
        self.lock = self.root / "trusted.json"
        self.a = "The peak was 157 ± 41 units."
        self.b = "In the full series the value was 157 units."
        self.source = self.root / "basis.txt"
        self.source.write_text("peak 157\n", "utf8")
        self.ledger = self.root / "data.tsv"
        self.ledger.write_text("printed\tin_artifact\tscope\tartifact\tlocator\n157\t157\t-\tbasis.txt\tpeak 157\n", "utf8")

    def audit(self, text, *, freeze=False, failed=False, extra=()):
        self.prose.write_bytes((text + "\n").encode())
        cmd = [sys.executable, "-I", "-B", "-X", "utf8", str(S / "audit-number-ledger.py"),
               "--ledger", "data.tsv", "--json", "--freeze-anchors" if freeze else "--check-anchors",
               "trusted.json", *extra]
        result = subprocess.run(cmd, cwd=self.root, capture_output=True, encoding="utf8", timeout=25)
        self.assertEqual(result.returncode, int(failed), result.stderr + result.stdout[:1000])
        data = json.loads(result.stdout)
        self.assertEqual(bool(data["hard_finding_count"]), failed)
        return data

    def test_locator_before_case_sensitive_suffix(self):
        self.source.write_text("Peak 157Hz.\n", "utf8")
        self.audit("Peak 157Hz.", freeze=True)
        self.audit("Peak 157Hz.")
        self.assertFalse(number["has_locator"]("peak 157MHz", "157mHz", number["NUMBER"]))

    def test_masked_by_correct_copy(self):
        original = self.a + " " + self.b
        lock = self.audit(original, freeze=True)["anchors"]
        self.assertEqual(lock["sentences"], 2)
        out = self.audit(original.replace("157", "175", 1), failed=True,
                         extra=("--anchor-sha256", lock["file_sha256"]))
        changed = [f for f in out["findings"] if f["kind"] == "anchor-number-changed"]
        self.assertEqual([(f["before"], f["after"]) for f in changed], [("157", "175")])
        self.assertEqual(out["anchors"]["matched"], 1)

    def test_unchanged_count_can_still_shift(self):
        self.audit(self.a + " " + self.b, freeze=True)
        out = self.audit(self.a.replace("157", "175") + " " + self.b + " We acquired 157 frames.", failed=True)
        self.assertEqual(out["anchors"]["changes"], 1)
        self.assertEqual(out["anchors"]["unverified"], 1)

    def test_ordered_roles_and_uncertainty(self):
        self.audit(self.a, freeze=True)
        d = self.audit("The peak was 41 ± 157 units.", failed=True)
        self.assertEqual(d["anchors"]["changes"], 2)
        d = self.audit("The peak was 157 ± 14 units.", failed=True)
        self.assertEqual(d["anchors"]["changes"], 1)

    def test_duplicate_template_cannot_pass(self):
        d = self.audit(self.a + " " + self.a.replace("157", "154"), freeze=True, failed=True)
        self.assertFalse(self.lock.exists())
        self.assertEqual(d["anchors"]["mode"], "blocked")
        self.audit(self.a, freeze=True)
        out = self.audit(self.a + " " + self.a, failed=True)
        self.assertEqual(out["anchors"]["unverified"], 1)
        self.assertEqual(out["anchors"]["changes"], 0)

    def test_reordering_and_rewording(self):
        self.audit(self.a + " " + self.b, freeze=True)
        self.audit(self.b + " " + self.a)
        moved = self.audit(self.b, failed=True)
        self.assertEqual(moved["anchors"]["unverified"], 1)
        changed = self.audit(self.a.replace("peak", "estimate") + " " + self.b, failed=True)
        self.assertEqual(changed["anchors"]["changes"], 0)
        self.assertGreater(changed["anchors"]["unverified"], 0)

    def test_cjk_and_different_units(self):
        self.audit("摘要报告157ms。正文另有157ms。", freeze=True)
        self.assertEqual(self.audit("摘要报告−157ms。正文另有157ms。", failed=True)["anchors"]["changes"], 1)
        self.assertGreater(self.audit("摘要报告157s。正文另有157ms。", failed=True)["anchors"]["unverified"], 0)

    def test_source_and_ledger_change(self):
        self.audit(self.a, freeze=True)
        self.source.write_text("peak 157 version two\n", "utf8")
        out = self.audit(self.a, failed=True)
        self.assertIn("anchor-input-changed", {f["kind"] for f in out["findings"]})
        self.source.write_text("peak 157\n", "utf8")
        self.ledger.write_bytes(self.ledger.read_bytes() + b"\n")
        self.audit(self.a, failed=True)

    def test_protected_snapshot(self):
        self.audit(self.a, freeze=True)
        before = self.lock.read_bytes()
        self.audit(self.a, freeze=True, failed=True)
        self.assertEqual(self.lock.read_bytes(), before)
        self.audit(self.a, failed=True, extra=("--anchor-sha256", "0" * 64))
        self.lock.write_bytes(before.replace(b'"157"', b'"175"'))
        self.assertEqual(self.audit(self.a, failed=True)["anchors"]["mode"], "blocked")

    def test_existing_failures_retained(self):
        self.audit(self.a, freeze=True)
        d = self.audit("The peak was 175 ± 41 units.", failed=True)
        kinds = {x["kind"] for x in d["findings"]}
        self.assertTrue({"number-not-in-manuscript", "anchor-number-changed"} <= kinds)

    def test_failed_freeze(self):
        self.audit("Only 74 units.", freeze=True, failed=True)
        self.assertFalse(self.lock.exists())


if __name__ == "__main__":
    unittest.main()
