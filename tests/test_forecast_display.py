"""Guard the offline forecast and the links shown with the institute's results."""

import unittest
from datetime import date
from unittest.mock import patch

import monitor


class ForecastDisplay(unittest.TestCase):
    def test_zero_score_explains_the_next_review_without_moving_the_dial(self):
        review = dict(at="2026-12-16T00:00:00-08:00", verified={}, spent_nusd=100)
        record = dict(started="2026-12-14T00:00:00-08:00", proof_plans={}, reviews=[review])
        empty = monitor.proof_snapshot(record)
        self.assertIn("尚未登记", empty["display"]["proof-speed-note"])
        record["proof_plans"]["a"] = {"step": 1, "conclusion": 99}
        pending = monitor.proof_snapshot(record)
        self.assertIn("方案已登记", pending["display"]["proof-speed-note"])
        self.assertEqual(empty["forecast"], pending["forecast"])
        self.assertEqual(pending["speed_score"], 0)
        record["reviews"].append(dict(review, verified={"a": {"step": "audit"}}))
        credited = monitor.proof_snapshot(record)
        self.assertAlmostEqual(credited["speed_score"], 54.6)
        self.assertNotIn("登记", credited["display"]["proof-speed-note"])
        record["reviews"].append(review)
        self.assertEqual(monitor.proof_snapshot(record)["display"], pending["display"])

    def test_forecast_numbers_and_separate_target_before_sync(self):
        home = monitor.dashboard_page("/").decode()
        snapshot = monitor.proof_snapshot(
            monitor.read(monitor.BASE / "dashboard/proof.json")
        )
        for key in snapshot["display"]:
            if key == "speed-angle":
                self.assertIn(f'rotate({snapshot["display"][key]}deg)', home)
                continue
            self.assertIn(f'id="{key}">{snapshot["display"][key]}<', home)
        self.assertNotIn("{{", home)

    def test_zero_then_observed_then_retracted(self):
        review = {
            "at": "2026-12-15T08:00:00-08:00",
            "points": 0,
            "spent_nusd": 72_000_000_000,
        }
        record = {"started": "2026-12-13T08:00:00-08:00", "reviews": [review]}
        zero = monitor.proof_snapshot(record)
        self.assertEqual(zero["forecast"]["basis"], "model")
        self.assertEqual(zero["estimate_basis"], "model")
        for field, expected in {
            "points": 0, "days_per_point": 4, "usd_per_point": 144,
            "remaining_days": 400, "remaining_usd": 14_400,
        }.items():
            self.assertEqual(zero["forecast"][field], expected)
            self.assertEqual(zero[field], expected)
        self.assertEqual(zero["target"]["days_per_point"], 1.82)
        self.assertIn("1.82 天", zero["display"]["target-pace"])
        self.assertEqual(zero["display"]["daily-pace"], "实测速率为每天 0 个百分点")
        self.assertIn("模型", zero["display"]["forecast-basis"])
        self.assertEqual(zero["daily_points"], 0)
        self.assertEqual(zero["speed_score"], 0)
        self.assertAlmostEqual(zero["target"]["daily_points"], 100 / 182)
        self.assertNotIn("planning", zero)
        self.assertEqual(zero["display"]["proof-days"], "4.00 天")
        self.assertEqual(zero["display"]["proof-cost"], "$144.00")
        self.assertEqual(zero["display"]["remaining-time"], "400.00 天")
        self.assertEqual(zero["display"]["remaining-cost"], "$14,400.00")
        self.assertEqual(zero["display"]["speed-value"], "0 分")
        self.assertEqual(zero["display"]["proof-speed"], "0 分")
        self.assertEqual(zero["display"]["speed-angle"], "-90")
        record["reviews"].append(dict(review, points=2))
        observed = monitor.proof_snapshot(record)
        self.assertEqual(observed["forecast"]["basis"], "observed")
        self.assertAlmostEqual(observed["speed_score"], 109.2)
        self.assertIn("实测", observed["display"]["forecast-basis"])
        self.assertEqual(observed["display"]["speed-value"], "109.2 分")
        self.assertEqual(observed["display"]["proof-speed"], "109.2 分")
        self.assertEqual(observed["display"]["speed-angle"], "73.8")
        for key in ("points", "days_per_point", "usd_per_point", "remaining_days", "remaining_usd"):
            self.assertEqual(observed["forecast"][key], observed[key])
        self.assertAlmostEqual(observed["target"]["days_per_point"], 182 / 98)
        for field in ("time-label", "cost-label"):
            self.assertEqual(observed["display"][field], zero["display"][field])
        self.assertEqual(observed["display"]["proof-days"], "1.00 天")
        self.assertEqual(observed["display"]["remaining-time"], "98.00 天")
        self.assertEqual(observed["display"]["proof-cost"], "$36.00")
        record["reviews"].append(dict(review, at="2026-12-16T08:00:00-08:00",
                                      spent_nusd=80_000_000_000))
        retracted = monitor.proof_snapshot(record)
        self.assertEqual(retracted["forecast"]["basis"], "model")
        self.assertEqual(retracted["speed_score"], 0)
        self.assertEqual(retracted["display"]["proof-progress"], "0%")
        self.assertEqual(retracted["display"]["remaining-time"], "600.00 天")
        self.assertEqual(retracted["display"]["remaining-cost"], "$16,000.00")

    def test_reviewed_proof_credit(self):
        review = dict(at="2026-12-15T08:00:00-08:00", spent_nusd=72_000_000_000)
        record = {
            "started": "2026-12-13T08:00:00-08:00",
            "proof_plans": {
                "a": {"lemma": 2, "conclusion": 98},
                "b": {"bound": 3, "conclusion": 97},
            },
            "reviews": [],
        }

        def assess(evidence):
            record["reviews"].append(dict(review, verified=evidence))
            return monitor.proof_snapshot(record)["forecast"]

        zero = assess({})
        self.assertEqual(zero["points"], 0)
        best = assess({"a": {"lemma": "review-a"}, "b": {"bound": "review-b"}})
        self.assertEqual(best["points"], 3)
        self.assertEqual(best["usd_per_point"], 24)
        self.assertEqual(assess({"a": {"lemma": "review-a"}})["points"], 2)
        self.assertEqual(assess({}), zero)
        complete = assess({"a": {"lemma": "review-a", "conclusion": "final-review"}})
        self.assertEqual(complete["points"], 100)
        self.assertEqual(complete["remaining_days"], 0)
        self.assertEqual(complete["remaining_usd"], 0)
        for invalid in ({"lemma": " "}, {"experiment": "passed"}, {"conclusion": "alone"}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                assess({"a": invalid})
        record["proof_plans"]["a"]["lemma"] = 100
        with self.assertRaises(ValueError):
            assess({"a": {"lemma": "review-a"}})

    def test_first_verified_point_can_have_zero_cost(self):
        review = dict(at="2026-12-15T08:00:00-08:00", points=1, spent_nusd=0)
        record = dict(started="2026-12-13T08:00:00-08:00", reviews=[review])
        display = monitor.proof_snapshot(record)["display"]
        self.assertEqual(display["proof-days"], "2.00 天")
        self.assertEqual(display["proof-cost"], "$0.00")

    def test_model_and_observed_forecasts_use_unrounded_totals(self):
        review = dict(at="2026-12-15T22:26:00-08:00", verified={}, spent_nusd=70_533_824_600)
        record = dict(started="2026-12-13T23:42:40-08:00", proof_plans={}, reviews=[review])
        display = monitor.proof_snapshot(record)["display"]
        self.assertEqual(display["proof-progress"], "0%")
        self.assertEqual(display["proof-days"], "3.89 天")
        self.assertEqual(display["proof-cost"], "$141.07")
        self.assertEqual(display["remaining-time"], "389.35 天")
        self.assertEqual(display["remaining-cost"], "$14,106.76")
        record["proof_plans"]["a"] = {"lemma": 3, "conclusion": 97}
        record["reviews"].append(dict(review, verified={"a": {"lemma": "review-a"}}))
        display = monitor.proof_snapshot(record)["display"]
        self.assertEqual(display["proof-days"], "0.65 天")
        self.assertEqual(display["proof-cost"], "$23.51")
        self.assertEqual(display["remaining-cost"], "$2,280.59")

    def test_changing_deadline_cannot_change_actual_pace_or_forecast(self):
        for points in (0, 1, 100):
            with self.subTest(points=points):
                review = dict(at="2026-12-15T08:00:00-08:00", points=points, spent_nusd=72_000_000_000)
                record = dict(started="2026-11-15T08:00:00-08:00", reviews=[review])
                actual = monitor.proof_snapshot(record)
                with patch.object(monitor, "PROOF_TARGET", date(2027, 1, 1)):
                    changed = monitor.proof_snapshot(record)
                self.assertEqual(actual["forecast"], changed["forecast"])
                for field, value in actual["display"].items():
                    if field not in ("target-title", "target-pace"):
                        self.assertEqual(value, changed["display"][field])
                if points == 1:
                    self.assertEqual(actual["display"]["remaining-time"], "2,970.00 天")
                if points == 100:
                    self.assertIsNone(actual["target"]["days_per_point"])

    def test_proof_speed_reference_and_dial_limit(self):
        review = dict(at="2026-12-15T22:53:45-08:00", points=0, spent_nusd=78_060_964_600)
        record = dict(started="2026-12-13T23:42:40-08:00", reviews=[review])
        display = monitor.proof_snapshot(record)["display"]
        self.assertEqual(display["remaining-time"], "393.21 天")
        self.assertEqual(display["remaining-cost"], "$15,612.19")
        self.assertNotIn("scenario-note", display)
        self.assertNotIn("budget-horizon", display)
        record["started"] = "2026-12-01T00:00:00-08:00"
        review.update(at="2027-03-02T00:00:00-08:00", points=50)
        self.assertAlmostEqual(monitor.proof_snapshot(record)["speed_score"], 60)
        review.update(points=100)
        complete = monitor.proof_snapshot(record)
        self.assertEqual(complete["display"]["remaining-cost"], "$0.00")
        self.assertEqual(complete["display"]["remaining-time"], "0.00 天")
        self.assertEqual(complete["display"]["speed-angle"], "90")
        review.update(at="2026-12-02T00:00:00-08:00", points=2)
        fast = monitor.proof_snapshot(record)["display"]
        self.assertEqual(fast["speed-angle"], "90")
        self.assertEqual(fast["speed-value"], "218.4 分")
        self.assertEqual(fast["proof-speed"], fast["speed-value"])

    def test_publication_links(self):
        page = monitor.dashboard_page("/results").decode()
        repo = "https://github.com/yangjuns/lean-complexity-notes"
        self.assertIn("已公开 14 篇 · 1 篇预印本，13 篇研究短文", page)
        self.assertEqual(page.count('class="publication"'), 14)
        self.assertIn("合集 v1.11.0 的十四篇成果", page)
        self.assertEqual(page.count(f'href="{repo}"'), 1)

        def publication(anchor):
            self.assertIn(f'href="#{anchor}"', page)
            tag = f'<article id="{anchor}" class="publication">'
            self.assertEqual(page.count(tag), 1)
            return page.split(tag, 1)[1].split("</article>", 1)[0]

        original = ("diagonal", "affine", "reveal", "matching", "subset", "projection", "width", "sat")
        notes = {name: ("v1.6.0", name) for name in original}
        notes["preview"] = ("v1.7.0", "masks")
        notes["sparse"] = ("v1.8.0", "sparse")
        notes["hitting"] = ("v1.9.0", "hitting")
        notes["negative"] = ("v1.10.1", "negative")
        notes["omission"] = ("v1.11.0", "omission")
        for anchor, (release, folder) in notes.items():
            with self.subTest(anchor=anchor, release=release):
                article = publication(anchor)
                self.assertIn(f'href="{repo}/tree/{release}"', article)
                files = ("paper.md", "Main.lean", "AUDIT.md")
                if anchor in ("preview", "diagonal", "matching", "subset", "sparse",
                              "hitting", "negative", "omission"):
                    files += ("paper.pdf",)
                for file in files:
                    self.assertIn(f'href="{repo}/blob/{release}/{folder}/{file}"', article)

        paper = publication("paper")
        for file in ("paper.pdf", "Main.lean", "Audit.lean"):
            self.assertIn(f'href="{repo}/blob/v1.6.0/depth-four/{file}"', paper)
        self.assertIn(f'href="{repo}/tree/v1.6.0/depth-four"', paper)
        self.assertIn(f'href="{repo}/releases/download/v1.6.0/paper.pdf"', paper)
        preview = publication("preview")
        self.assertIn(f'href="{repo}/tree/v1.6.0/preview"', preview)
        self.assertIn("v1.7.0 扩展版", preview)
        hitting = publication("hitting")
        self.assertIn('href="#hitting">统一间距 · 16 分</a>', page)
        self.assertIn("可数反复命中族的统一间距判据", hitting)
        self.assertIn("Uniform spacing for countably tall families", hitting)
        self.assertIn("UniformSpacing", hitting)
        self.assertIn("<strong>16</strong> / 100", hitting)
        self.assertIn("本所预估", hitting)
        self.assertIn("学术优先权未核定", hitting)
        self.assertIn("尚未经同行评审", hitting)
        for label, score in (("问题重要性", 4), ("新增贡献", 3), ("技术深度", 4), ("可复用性", 5)):
            self.assertIn(f"<dt>{label}</dt><dd>{score} / 25</dd>", hitting)
        negative = publication("negative")
        self.assertIn('href="#negative">负证书下界 · 13 分</a>', page)
        self.assertIn("无相邻选点的负证书下界", negative)
        self.assertIn("Negative certificates for separated selection", negative)
        self.assertIn("NegativeCells", negative)
        self.assertIn("v1.10.1 修订版", negative)
        self.assertNotIn("v1.10.0", negative)
        self.assertIn("阅读 PDF ↗", negative)
        self.assertIn("20 项审计", negative)
        self.assertIn("20 条 Lean 定理", negative)
        for theorem in ("zeroPersists", "eventuallyPositive", "alternatingValues", "adjacentNotSufficient"):
            self.assertIn(theorem, negative)
        self.assertIn("k(2m) = 0", negative)
        self.assertIn("k(2m+1) = m+1", negative)
        self.assertIn("相邻预算之和趋于无穷，仍不足以保证两行", negative)
        self.assertIn("不能推及一般计算", negative)
        self.assertIn("对所有充分大的 t，都有 k(t) + k(t+1) ≥ r", negative)
        self.assertIn("尚未经同行评审", negative)
        self.assertIn("本所预估", negative)
        self.assertIn("<strong>13</strong> / 100", negative)
        for label, score in (("问题重要性", 3), ("新增贡献", 2), ("技术深度", 4), ("可复用性", 4)):
            self.assertIn(f"<dt>{label}</dt><dd>{score} / 25</dd>", negative)
        omission = publication("omission")
        self.assertIn('href="#omission">短证书缺陷 · 14 分</a>', page)
        self.assertIn("短证书的局部缺陷与见证条件", omission)
        self.assertIn("Where short certificates fail", omission)
        self.assertIn("40 条 Lean 定理", omission)
        for namespace in ("LocalOmission", "UnionOmission", "PromiseOmission", "RootOmission"):
            self.assertIn(namespace, omission)
        self.assertIn("未得到复杂性类分离", omission)
        self.assertIn("尚未经同行评审", omission)
        self.assertIn("不主张原创性", omission)
        self.assertIn("本所预估", omission)
        self.assertIn("<strong>14</strong> / 100", omission)
        for label, score in (("问题重要性", 4), ("新增贡献", 2), ("技术深度", 3), ("可复用性", 5)):
            self.assertIn(f"<dt>{label}</dt><dd>{score} / 25</dd>", omission)
        sparse = publication("sparse")
        self.assertIn('href="#sparse">对数前缀 · 11 分</a>', page)
        self.assertIn("<strong>11</strong> / 100", sparse)
        self.assertIn("12 条 Lean 定理", sparse)
        self.assertIn("阅读 PDF · 2 页", sparse)
        for label, score in (("问题重要性", 3), ("新增贡献", 2), ("技术深度", 2), ("可复用性", 4)):
            self.assertIn(f"<dt>{label}</dt><dd>{score} / 25</dd>", sparse)
        self.assertNotIn("github.com/yangjuns/lean-width-five", page)
        self.assertEqual(page.count('href="/results"'), 1)
        self.assertEqual(page.count("<h1>本所成果</h1>"), 1)
        self.assertNotIn("学术贡献", page)
        self.assertNotIn("github.com/yangjuns/width-five-backdoors", page)
        self.assertNotIn("github.com/yangjuns/math_research", page)
        self.assertIn("预印本", page)
        self.assertIn("impact", page)
        self.assertIn('href="/notes/frequency"', page)

    def test_target_expiry_keeps_model_forecast_even_with_zero_cost(self):
        record = {
            "started": "2026-12-13T08:00:00-08:00",
            "reviews": [dict(at="2027-06-16T08:00:00-07:00", points=0, spent_nusd=0)],
        }
        snapshot = monitor.proof_snapshot(record)
        self.assertIsNone(snapshot["target"]["days_per_point"])
        self.assertIsNone(snapshot["target"]["daily_points"])
        self.assertEqual(snapshot["forecast"]["basis"], "model")
        self.assertEqual(snapshot["display"]["proof-days"], "369.92 天")
        self.assertEqual(snapshot["display"]["proof-cost"], "$0.00")
        self.assertEqual(snapshot["display"]["remaining-time"], "36,991.67 天")
        self.assertEqual(snapshot["display"]["remaining-cost"], "$0.00")
        self.assertEqual(snapshot["forecast"]["remaining_usd"], 0)
