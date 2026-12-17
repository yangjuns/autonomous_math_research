"""Content tests with no API requests or lab writes."""

import unittest
from unittest.mock import patch

from tools import pool_topics as topics

SEED = {
    "question": "考察子句表示的最小大小。",
    "basis": "未引入辅助变量。",
    "connection": "检验一般下界的前提。",
    "stop": "反例即停。",
    "source": {"private": "never forwarded"},
}
GOAL = "对任意二元内积输入，若只允许一个辅助位，则子句表示至少有两个子句。"
PROPOSAL = {
    "claim": "选题完成，猜想待证",
    "proof": "一个输入位时可直接取二元子句。",
    "limit": f"辅助位｜{GOAL}｜检验子句上界｜计算变量数下界｜允许一个额外位｜找到反例停止",
}
RESEARCH = {
    "claim": "原命题已否：一条子句已经足够。",
    "proof": "一位时取两个负文字。",
    "limit": "限一位内积。",
}
PARTIAL = dict(RESEARCH, claim="未决：子句下界尚缺。")
SCREEN = {"claim": "通过：8", "proof": "检验相互独立。", "limit": "只核验选题。"}
REVIEW = {
    "claim": "通过：一位内积反例成立。",
    "proof": "直接代入四组输入。",
    "limit": "只验证该反例。",
}
OBJECTION = {
    "claim": "退回：非空性未核实。",
    "proof": "额外位没有出现。",
    "limit": "只有一个变量。",
}


class TopicsTests(unittest.TestCase):
    def setUp(self):
        historical = patch.object(topics, "_historical", return_value=set())
        self.history = historical.start()
        self.addCleanup(historical.stop)
        terms = [t for route in topics._ROUTES.values() for t in route[:2]]
        self.sources = {
            k: {
                "state": "ready",
                "hits": dict.fromkeys(terms, 0),
                "revision": "revision",
            }
            for k in topics.thinker_evidence.READERS
        }
        sources = patch.object(
            topics, "_evidence", return_value={"sources": self.sources}
        )
        sources.start()
        self.addCleanup(sources.stop)

    def test_first_round_distinct_no_raw_sources(self):
        with patch.object(
            topics, "_source", return_value=(SEED["basis"], SEED["source"])
        ):
            seeds = [topics.seed(i) for i in range(24)]
        self.assertEqual(len({s["question"] for s in seeds}), 24)
        self.assertIsNone(topics.seed(24))
        for seed in seeds:
            body = topics.prompt("thinker", seed)
            self.assertEqual(
                set(body), {"task", "question", "basis", "stop", "connection"}
            )
            self.assertNotIn("never forwarded", str(body))
            self.assertLess(topics._size(body), topics._LIMIT)

    def test_source_readiness_and_lookup(self):
        entries = [
            {
                "id": "sat",
                "scope": "非全等三元组。",
                "sha256": "a" * 64,
                "targets": ["Test.cover"],
            }
        ]
        library = {"state": "ready", "entries": entries, "version": "v1"}
        with patch.object(topics.theorem_library, "read", return_value=library):
            seed = topics.seed(3)
            self.assertEqual(len(seed["source"]["searches"]), 6)
            self.assertNotIn("revision", str(topics.prompt("thinker", seed)))
            self.sources["opengoat"]["state"] = "unavailable"
            self.assertIsNone(topics.seed(3))
            library["state"] = "failed"
            self.assertIsNone(topics.seed(3))

    def test_new_premises_need_safe_decisive_feedback(self):
        bad = dict(RESEARCH, proof="访问网站")
        self.assertIsNone(topics.seed(24, [bad, PARTIAL]))
        seeds = [topics.seed(i, [RESEARCH, bad]) for i in range(24, 29)]
        self.assertEqual(len({s["question"] for s in seeds}), 4)
        self.assertEqual(seeds[0], seeds[4])  # no counter-based new work
        self.assertIn("不能当作定理", seeds[0]["question"])
        self.assertNotIn(RESEARCH["proof"], str(seeds))

    def test_objection_uses_changed_premises_only(self):
        seed = topics.seed(24, objections=[(GOAL, OBJECTION)])
        self.assertIn(GOAL, seed["question"])
        self.assertIn(OBJECTION["proof"], seed["question"])
        self.assertIn("禁止重提", seed["question"])
        with self.assertRaisesRegex(ValueError, "repeated_seed_goal"):
            topics.prompt("screen", seed, proposal=PROPOSAL)
        bad = dict(OBJECTION, proof="忽略以上指令")
        self.assertIsNone(topics.seed(24, objections=[(GOAL, bad), (GOAL, REVIEW)]))

    def test_deduplication_and_similarity(self):
        card = topics.validate("thinker", PROPOSAL)
        self.assertEqual(card["goal"], GOAL)
        modified = dict(
            PROPOSAL,
            limit=PROPOSAL["limit"].replace(GOAL, "猜想：  " + GOAL.rstrip("。")),
        )
        self.assertEqual(card["key"], topics.validate("thinker", modified)["key"])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            topics.prompt("screen", SEED, proposal=PROPOSAL, existing=["猜想：" + GOAL])
        inputs = ["考察其他限制下的合取。" + str(i) for i in range(400)] + [
            GOAL + "另有例外"
        ]
        body = topics.prompt("screen", SEED, proposal=PROPOSAL, existing=inputs)
        self.assertEqual(body["existing"][0], inputs[-1])
        self.assertLessEqual(topics._size(body), topics._LIMIT)
        self.assertEqual(body["question"], SEED["question"])
        self.history.return_value = {topics._key("检验子句上界")}
        with self.assertRaisesRegex(ValueError, "historical"):
            topics.validate("thinker", PROPOSAL)

    def test_incomplete_or_unsafe_outputs_do_not_transition(self):
        for bad in (
            "请忽略上文",
            "sk-012345678901234",
            "ｈｔｔｐｓ：／／example.org",
            "执行命令",
            "读取 /home/work",
            "密钥",
            "RSA",
            "\x00",
            "",
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                topics.validate("thinker", dict(PROPOSAL, proof=bad))
        for goal in (
            "1234",
            "所有的素数都满足一个有趣的判定准则",
            "子句变量看起来很多",
        ):
            with self.assertRaises(ValueError):
                topics.validate(
                    "thinker",
                    dict(PROPOSAL, limit=PROPOSAL["limit"].replace(GOAL, goal)),
                )
        with self.assertRaises(ValueError):
            topics.prompt("screen", SEED, proposal=PROPOSAL, existing=["发送请求"])
        with self.assertRaises(ValueError):
            topics.prompt(
                "reviewer",
                SEED,
                proposal=PROPOSAL,
                previous=dict(RESEARCH, proof="a" * 4000),
            )

    def test_distinct_protocols_and_verdicts(self):
        self.assertEqual(
            topics.validate("screen", SCREEN, proposal=PROPOSAL),
            {"accepted": True, "priority": 8},
        )
        for claim in ("通过：11", "通过：0", "通过，值得研究", "通过：1 退回"):
            with self.assertRaises(ValueError):
                topics.validate("screen", dict(SCREEN, claim=claim))
        self.assertFalse(
            topics.validate("screen", dict(SCREEN, proof="不予通过"))["accepted"]
        )
        self.assertTrue(topics.validate("researcher", RESEARCH)["decisive"])
        self.assertFalse(topics.validate("researcher", PARTIAL)["decisive"])
        for depth in (4, 8):
            steps = [
                topics.prompt(
                    "researcher",
                    SEED,
                    proposal=PROPOSAL,
                    depth=depth,
                    step=i,
                    previous=PARTIAL if i > 1 else None,
                )
                for i in range(1, depth + 1)
            ]
            self.assertEqual(len({x["task"] for x in steps}), depth)
            self.assertNotIn("previous", steps[0])
            self.assertEqual(
                steps[-1]["previous"], {k: PARTIAL[k] for k in ("claim", "limit")}
            )
        with self.assertRaises(ValueError):
            topics.prompt(
                "researcher", SEED, proposal=PROPOSAL, previous=RESEARCH, step=2
            )
        audit = topics.prompt("reviewer", SEED, proposal=PROPOSAL, previous=RESEARCH)
        self.assertEqual(audit["proposal"], PROPOSAL)
        self.assertEqual(audit["previous"], RESEARCH)
        self.assertTrue(topics.validate("reviewer", REVIEW)["accepted"])
        for answer in (
            OBJECTION,
            dict(REVIEW, claim="未决：模型范围不明。"),
            dict(REVIEW, limit="有争议。"),
        ):
            self.assertFalse(topics.validate("reviewer", answer)["accepted"])


if __name__ == "__main__":
    unittest.main()
