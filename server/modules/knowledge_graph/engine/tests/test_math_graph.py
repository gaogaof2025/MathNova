from pathlib import Path
import unittest

from server.modules.knowledge_graph.engine import Concept, MathPrerequisiteGraph
from server.modules.knowledge_graph.engine.__main__ import render_coverage
from server.modules.knowledge_graph.engine.knowledge_graph import COURSE_FILES


class MathGraphTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = MathPrerequisiteGraph()

    def test_course_coverage(self):
        self.assertEqual({c for c, _ in COURSE_FILES}, {"小学", "初中", "高中"})
        self.assertEqual({section.course for section in self.graph.coverage}, {c for c, _ in COURSE_FILES})
        self.assertEqual(len(self.graph.concepts), 578)
        self.assertEqual(len(self.graph.relationship_strengths), 1095)
        for stage in ("第一学段", "第二学段", "第三学段", "第四学段"):
            prefixes = {s.area.split("/")[1] for s in self.graph.coverage if s.area.startswith(stage + "/")}
            self.assertEqual(prefixes, {"数与代数", "图形与几何", "统计与概率", "综合与实践"})

        covered = set()
        for section in self.graph.coverage:
            self.assertTrue(section.pages and section.requirement and section.concepts)
            self.assertEqual(len(section.concepts), len(set(section.concepts)))
            covered.update(section.concepts)
        self.assertEqual(covered, set(self.graph.concepts))
        self.assertIn(
            "闭区间最值与优化",
            {node.name for node in self.graph.list_course_concepts("高中")},
        )
        self.assertIn(
            "拉格朗日中值定理",
            {node.name for node in self.graph.list_course_concepts("高中")},
        )

    def test_every_endpoint_and_order(self):
        for title in self.graph.concepts:
            ancestors = self.graph.get_all_prerequisites(title)
            self.assertNotIn(title, ancestors)
            self.assertEqual(len(ancestors), len(set(ancestors)))
            ordering = {node: i for i, node in enumerate([*ancestors, title])}
            for node in ordering:
                for parent in self.graph.get_prerequisites(node):
                    self.assertLess(ordering[parent], ordering[node])
                    self.assertIn(node, self.graph.dependents[parent])
                    self.assertIn((parent, node), self.graph.relationship_strengths)

    def test_reject_invalid_updates(self):
        graph = MathPrerequisiteGraph()
        with self.assertRaisesRegex(ValueError, "重复"):
            graph.add_concept(Concept("通分", description="重复"))
        with self.assertRaisesRegex(ValueError, "未注册"):
            graph.add_prerequisite("通分", "不存在的节点")
        with self.assertRaisesRegex(ValueError, "重复"):
            graph.add_prerequisite("异分母分数加减法", "通分")
        with self.assertRaisesRegex(ValueError, "循环"):
            graph.add_prerequisite("通分", "异分母分数加减法")
        with self.assertRaisesRegex(ValueError, "循环"):
            graph.add_prerequisite("通分", "通分")

    def test_topic_detection_and_gap_scenarios(self):
        cases = (
            ("我想学异分母分数加减", "异分母分数加减法", "通分", "最小公倍数"),
            ("请讲相似三角形的性质", "相似三角形的性质", "相似三角形的判定", "平行线分线段成比例"),
            ("用导数判断函数单调性", "用导数判断函数单调性", "函数的单调性", "导数的概念与几何意义"),
            ("请讲一元二次不等式", "一元二次不等式的图象解法", "二次函数的图象与性质", "一元二次方程根的判别式"),
        )
        for message, target, direct, indirect in cases:
            with self.subTest(target=target):
                self.assertEqual(self.graph.detect_topic(message), target)
                self.assertIn(direct, self.graph.get_prerequisites(target))
                self.assertIn(indirect, self.graph.get_all_prerequisites(target))
                gaps_before = self.graph.get_gaps(target, ())
                gaps_after = self.graph.get_gaps(target, {direct})
                self.assertEqual(gaps_after, [node for node in gaps_before if node != direct])
                self.assertIn(indirect, gaps_after)
                path = self.graph.get_learning_path(direct, target)
                self.assertEqual((path[0], path[-1]), (direct, target))

    def test_coverage_export_matches_files(self):
        package = Path(__file__).resolve().parents[1]
        self.assertEqual((package / "coverage.md").read_text(encoding="utf-8"), render_coverage(self.graph))

    def test_unknown_and_course_prerequisites(self):
        from server.modules.knowledge_graph.service import prerequisite_context

        self.assertIsNone(self.graph.detect_topic("光合作用"))
        self.assertEqual(prerequisite_context("光合作用", {}), {"status": "not_found"})
        result = prerequisite_context("异分母分数加减法", {"通分": "weak"})
        self.assertEqual(result["recommended_next"], "通分")
        self.assertEqual(
            next(item["mastery"] for item in result["direct_prerequisites"] if item["concept"] == "通分"),
            "weak",
        )
