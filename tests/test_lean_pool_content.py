"""Static adversarial fixtures only. No Lean executable or API call."""

from unittest import TestCase
from unittest.mock import patch

from tools import lean_pool_content as content

LEAN = (
    "set_option autoImplicit false\nnamespace Pool\n"
    "def f (a b : Bool) : Bool := Bool.and a b\n"
    "theorem result : ∃ a b : Bool, f a b = false := by\n"
    "  exact ⟨true, false, rfl⟩\nend Pool\n"
)
FORM = {"claim": "形式化完成", "proof": LEAN, "limit": "只否定指定的全称命题。"}
AUDIT = {
    "claim": "通过",
    "proof": "定义一致：合取由布尔类型上的与表示｜量词一致：全称否定对应两个存在量词｜"
    "假设一致：两个输入均属于布尔类型｜结论一致：合取为假即给出反例",
    "limit": "范围一致：只否定指定的二元合取命题",
}
GOAL = "对所有布尔变量 a 和 b，合取结果都为真。"
DESIGN = {
    "claim": "选题完成，猜想待证",
    "proof": "取两个真值。",
    "limit": f"布尔合取｜{GOAL}｜考察全真输入｜计算混合输入｜允许混合输入｜反例即停",
}
DRAFT = {
    "claim": "原命题已否：混合输入给出反例。",
    "proof": "真与假的合取为假。",
    "limit": "仅否定本命题。",
}
REVIEW = {
    "claim": "通过：混合输入反例正确。",
    "proof": "直接代入。",
    "limit": "只检查该反例。",
}


def row(answer):
    return {"answer": answer, "state": "done", "operation": "not for export"}


def dossier():
    return {
        "proposal": row(DESIGN),
        "research": [row(DRAFT)],
        "review": row(REVIEW),
        "uid": "local",
        "evidence_sha256": "abc",
        "baseline": "local",
        "scope": {"status": "private"},
    }


class ContentTests(TestCase):
    def test_prompt_projects_math_and_binds_source(self):
        packet = dossier()
        for claim in ("原命题已证：检查全部输入。", DRAFT["claim"]):
            packet["research"] = [row(dict(DRAFT, claim=claim))]
            draft = content.prompt("formalize", packet)
            self.assertEqual(set(draft), {"task", "goal", "research"})
            self.assertEqual(draft["goal"], GOAL)
            self.assertEqual(draft["research"]["claim"], claim)
            self.assertIn("反例", draft["task"])
            audit = content.prompt("audit", packet, LEAN)
            self.assertEqual(set(audit), set(draft) | {"source"})
            self.assertEqual(audit["source"], LEAN)
            self.assertNotIn("local", str(audit))
            self.assertNotIn(REVIEW["claim"], str(audit))
            self.assertNotEqual(draft["task"], audit["task"])

    def test_block_incomplete_or_disputed_chains(self):
        for packet in (
            None,
            {},
            dict(dossier(), research=[]),
            dict(dossier(), research=[row(dict(DRAFT, claim="未决：证明不全"))]),
            dict(dossier(), review=row(dict(REVIEW, claim="退回：疑义"))),
            dict(dossier(), proposal=dict(row(DESIGN), state="failed")),
            dict(dossier(), review=row(dict(REVIEW, proof="访问网站"))),
        ):
            with self.subTest(packet=packet), self.assertRaises(ValueError):
                content.prompt("formalize", packet)
        for stage, source in (
            ("run", None),
            ("formalize", LEAN),
            ("audit", None),
            ("audit", LEAN.replace("Bool.and", "IO.run")),
        ):
            with self.assertRaises(ValueError):
                content.prompt(stage, dossier(), source)

    def test_complete_single_target_no_execution(self):
        with (
            patch("subprocess.run", side_effect=AssertionError),
            patch("subprocess.Popen", side_effect=AssertionError),
        ):
            self.assertEqual(content.source(FORM), LEAN)
            self.assertEqual(content.source(dict(FORM, proof=LEAN.rstrip())), LEAN)
            self.assertEqual(
                content.check_source(LEAN.replace("def f", "abbrev f")),
                LEAN.replace("def f", "abbrev f"),
            )
        for bad in (
            None,
            {},
            dict(FORM, proof=b"binary"),
            dict(FORM, extra=1),
            dict(FORM, claim="未决"),
            dict(FORM, limit="证明未决"),
            dict(FORM, limit="仅证明部分"),
        ):
            with self.assertRaises(ValueError):
                content.source(bad)

    def test_source_rejects_commands_hidden_declarations_and_escapes(self):
        for text in (
            "sorry",
            "sorryAx",
            "admit",
            "native_decide",
            "decide +native",
            "ofReduceBool",
            "Lean.ofReduceNat",
            "unsafeCast",
            "run_meta",
            "run_tac",
            "run_cmd",
            "elab",
            "#eval",
            "#print axioms",
            "macro_rules",
            "IO.println",
            "initialize",
            "with_unfolding_all",
            "attribute",
            "extern",
            "loadDynlib",
            "axiom h : False",
            "private theorem x : True := True.intro",
            "meta def",
            "theorem y : False := by",
            "import Init",
            "import Mathlib",
            "open Lean",
            "end Pool",
            "set_option autoImplicit true",
            "namespace Other",
            "section",
            "rfl -- ignored",
            "/- ignored -/",
            "sorry\u200b",
            "sоrry",
            "«sorry»",
            "0" * 512,
            '"text"',
            "a?",
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                content.source(
                    dict(FORM, proof=LEAN.replace("exact", text + "\n  exact"))
                )

    def test_bad_scope_and_size(self):
        for bad in (
            "import Init\n" + LEAN,
            LEAN + "#eval 1",
            LEAN.replace("Pool", "Other"),
            LEAN.replace("result", "other"),
            LEAN.replace("def f", "theorem f"),
            LEAN.replace("def f", "def helper"),
            LEAN.replace("false\nnamespace", "true\nnamespace"),
            LEAN.replace("∃ a b : Bool, f a b = false", "True"),
            LEAN.replace("exact", " " * 6000),
            LEAN.replace("∃ a b : Bool, f a b = false", "0 = 0"),
            LEAN.replace("∃ a b : Bool, f a b = false", "P → P"),
            LEAN.replace("exact", "∀" * 3000),
            LEAN.replace("  exact", "\texact"),
        ):
            with self.assertRaises(ValueError):
                content.check_source(bad)

    def test_semantic_audit_requires_evidence_not_vote(self):
        self.assertTrue(content.audit(AUDIT))
        for verdict in ("退回", "未决"):
            self.assertFalse(content.audit(dict(AUDIT, claim=verdict)))
        for bad in ("通过。待复核", "未通过", "有条件通过", "通过：没问题"):
            with self.assertRaises(ValueError):
                content.audit(dict(AUDIT, claim=bad))
        for bad in (
            dict(AUDIT, proof="全对"),
            dict(AUDIT, limit="范围一致：是"),
            dict(AUDIT, proof=AUDIT["proof"].replace("量词一致", "定义一致")),
            dict(
                AUDIT,
                proof=AUDIT["proof"].replace(
                    "合取为假即给出反例", "两个输入均属于布尔类型"
                ),
            ),
        ):
            with self.assertRaises(ValueError):
                content.audit(bad)
        for note in (
            "存在额外假设",
            "结论不一致",
            "未 证 明",
            "未覆盖原范围",
            "有争议",
        ):
            self.assertFalse(
                content.audit(dict(AUDIT, limit=AUDIT["limit"] + "但" + note))
            )
