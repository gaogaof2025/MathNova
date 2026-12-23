"""在项目根目录运行 python -m zhishitupu 即可查询图谱。"""

import argparse
from collections import Counter

from .knowledge_graph import COURSE_FILES, MathPrerequisiteGraph


def render_coverage(graph: MathPrerequisiteGraph) -> str:
    lines = [
        "# 数学课标覆盖清单",
        "",
        "页码采用课标的印刷页。条目标题保留对应的学段、章节及内容要求编号。",
        "各行是对知识点及可检查能力的整理。跨课程复用的节点会在多个条目下出现。",
        "先修关系由本图谱按教学依赖整理，难度和学习时间为建议值。",
        "",
        "- [义务教育数学课程标准（2022 年版）]"
        "(https://www.moe.gov.cn/srcsite/A26/s8001/202204/W020220510531636118932.pdf#page=23)",
        "- [普通高中数学课程标准（2017 年版 2020 年修订）]"
        "(https://www.pep.com.cn/xw/zt/rjwy/gzkb2020/202205/P020220517519489596282.pdf#page=18)",
        "",
    ]
    for course, _ in COURSE_FILES:
        lines.extend((f"## {course}", ""))
        for section in graph.coverage:
            if section.course != course:
                continue
            lines.extend((
                f"### {section.title}",
                "",
                f"{section.area} · 第 {section.pages} 页",
                "",
                section.requirement,
                "",
                "| 知识点 | 可检查的能力 |",
                "| --- | --- |",
            ))
            for name in section.concepts:
                node = graph.concepts[name]
                lines.append(f"| {node.name} | {node.description} |")
            lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="查询小学、初中和高中数学先修图谱。")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--target", help="图谱中的概念名称或中文提问")
    mode.add_argument("--coverage", action="store_true", help="输出 Markdown 课标覆盖清单")
    parser.add_argument("--mastered", action="append", default=[], help="已掌握的规范概念名称，可多次使用")
    args = parser.parse_args()
    if args.mastered and not args.target:
        parser.error("--mastered 需要和 --target 一起使用")

    graph = MathPrerequisiteGraph()
    if args.coverage:
        print(render_coverage(graph), end="")
        return
    if args.target:
        title = args.target if args.target in graph.concepts else graph.detect_topic(args.target)
        if title is None:
            parser.error(f"找不到概念 {args.target!r}")
        unknown = [name for name in args.mastered if name not in graph.concepts]
        if unknown:
            parser.error("未识别的已掌握概念 " + "、".join(unknown))
        direct = graph.get_prerequisites(title)
        gaps = graph.get_gaps(title, args.mastered)
        print(f"学习目标  {title}")
        print("直接先修  " + ("、".join(direct) or "无"))
        print("待确认基础  " + ("、".join(gaps) or "无"))
        return

    print(f"独立概念 {len(graph.concepts)} 个，先修关系 {len(graph.relationship_strengths)} 条，课标分组 {len(graph.coverage)} 个")
    counts = Counter(node.topic_area.split("/")[0] for node in graph.get_all_concepts())
    for course, _ in COURSE_FILES:
        print(f"{course}  {counts[course]} 个独立概念，使用 {len(graph.list_course_concepts(course))} 个概念（含复用）")


if __name__ == "__main__":
    main()
