"""按原项目的 Concept 和 add_prerequisite 接口加载数学图谱。"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Iterator
import unicodedata
import json
from functools import lru_cache
import jieba


DIFFICULTIES = {"B": "beginner", "I": "intermediate", "A": "advanced"}
COURSE_FILES = (
    ("小学", "primary.txt"),
    ("初中", "middle.txt"),
    ("高中必修", "high_school_all.txt"),
    ("高中选择性必修", "high_school_all.txt"),
    ("高中选修A", "high_school_all.txt"),
    ("高中选修B", "high_school_all.txt"),
    ("高中选修C", "high_school_all.txt"),
    ("高中选修D", "high_school_all.txt"),
    ("高中选修E", "high_school_all.txt"),
)
DATA_DIR = Path(__file__).with_name("curriculum")


@dataclass
class Concept:
    name: str
    difficulty: str = "intermediate"
    topic_area: str = "数学"
    description: str = ""
    learning_time_minutes: int = 60
    keywords: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class CourseSection:
    course: str
    title: str
    area: str
    pages: str
    requirement: str
    concepts: tuple[str, ...]


def _items(value: str) -> list[str]:
    return [item.strip() for item in value.split(";") if item.strip()]


def _normalized(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).casefold()
    return "".join(text.split())


@lru_cache(maxsize=2048)
def _words(value: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(w for w in jieba.lcut(_normalized(value), HMM=False)
                               if len(w) >= 2 and w.isalnum() and w not in {"概念", "性质", "方法", "应用", "学习", "数学", "计算"}))


def _read_course(course: str, filename: str) -> Iterator[
    tuple[CourseSection, list[Concept], list[tuple[str, str]]]
]:
    sections = json.loads((DATA_DIR.parent / "course_sections.json").read_text(encoding="utf-8"))
    records: dict[str, tuple[list[str], int]] = {}
    for number, line in enumerate((DATA_DIR / filename).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        parts = [part.strip() for part in line.split("|")]
        if len(parts) != 6 or parts[0] in records:
            raise ValueError(f"{filename}:{number} 节点字段不完整或名称重复")
        records[parts[0]] = (parts, number)

    for data in sections:
        if data["course"] != course:
            continue
        section = CourseSection(**{**data, "concepts": tuple(data["concepts"])})
        nodes: list[Concept] = []
        edges: list[tuple[str, str]] = []
        for name in section.concepts:
            if name not in records:
                raise ValueError(f"{filename} 缺少课标映射节点：{name}")
            parts, number = records[name]
            _, difficulty, minutes, description, keywords, prerequisites = parts
            try:
                if difficulty not in DIFFICULTIES:
                    raise ValueError(f"难度必须为 B、I 或 A：{difficulty}")
                nodes.append(Concept(
                    name=name,
                    difficulty=DIFFICULTIES[difficulty],
                    topic_area=f"{course}/{section.area}",
                    description=description,
                    learning_time_minutes=int(minutes),
                    keywords=_items(keywords),
                ))
                edges.extend((name, parent) for parent in _items(prerequisites))
            except ValueError as error:
                raise ValueError(f"{filename}:{number} {error}") from error
        yield section, nodes, edges


class MathPrerequisiteGraph:
    """节点用名称寻址，边的方向为先修概念指向目标概念。"""

    def __init__(self) -> None:
        self.concepts: dict[str, Concept] = {}
        self.prerequisites: dict[str, set[str]] = {}
        self.dependents: dict[str, set[str]] = {}
        self.relationship_strengths: dict[tuple[str, str], float] = {}
        self.coverage: list[CourseSection] = []
        pending_edges: list[tuple[str, str]] = []

        for course, filename in COURSE_FILES:
            for section, nodes, edges in _read_course(course, filename):
                self.coverage.append(section)
                for node in nodes:
                    if node.name in self.concepts and filename == "high_school_all.txt":
                        existing = self.concepts[node.name]
                        if (existing.difficulty, existing.description, existing.learning_time_minutes, existing.keywords) != (node.difficulty, node.description, node.learning_time_minutes, node.keywords):
                            raise ValueError(f"复用节点属性不一致：{node.name}")
                        continue
                    self.add_concept(node)
                for edge in edges:
                    if edge not in pending_edges:
                        pending_edges.append(edge)
        for section in self.coverage:
            for name in section.concepts:
                if name not in self.concepts:
                    raise ValueError(f"课标映射引用了未知概念：{section.title} / {name}")
        for concept, prerequisite in pending_edges:
            self.add_prerequisite(concept, prerequisite)

    @property
    def graph(self) -> dict[str, list[str]]:
        return {name: sorted(parents) for name, parents in self.prerequisites.items()}

    def add_concept(self, concept: Concept) -> None:
        if not concept.name.strip() or concept.name in self.concepts:
            raise ValueError(f"概念名称为空或重复：{concept.name}")
        if concept.difficulty not in DIFFICULTIES.values():
            raise ValueError(f"无效的难度：{concept.difficulty}")
        if not concept.description.strip() or concept.learning_time_minutes <= 0:
            raise ValueError(f"缺少学习目标或有效学习时间：{concept.name}")
        self.concepts[concept.name] = concept
        self.prerequisites[concept.name] = set()
        self.dependents[concept.name] = set()

    def add_prerequisite(self, concept: str, prerequisite: str, strength: float = 1.0) -> None:
        if concept not in self.concepts or prerequisite not in self.concepts:
            raise ValueError(f"关系端点未注册：{prerequisite} → {concept}")
        if not 0 <= strength <= 1:
            raise ValueError(f"先修权重超出 0–1：{strength}")
        edge = (prerequisite, concept)
        if edge in self.relationship_strengths:
            raise ValueError(f"先修边重复：{prerequisite} → {concept}")
        if prerequisite == concept or concept in self.get_all_prerequisites(prerequisite):
            raise ValueError(f"先修边会形成循环：{prerequisite} → {concept}")
        self.prerequisites[concept].add(prerequisite)
        self.dependents[prerequisite].add(concept)
        self.relationship_strengths[edge] = strength

    def get_concept(self, name: str) -> Concept | None:
        return self.concepts.get(name)

    def get_all_concepts(self) -> list[Concept]:
        return list(self.concepts.values())

    def get_prerequisites(self, concept: str) -> list[str]:
        return sorted(self.prerequisites.get(concept, ()))

    def get_all_prerequisites(self, concept: str) -> list[str]:
        """返回直接及间接先修，基础概念在依赖它的概念之前。"""
        seen: set[str] = set()
        ordered: list[str] = []

        def visit(name: str) -> None:
            if name in seen:
                return
            seen.add(name)
            for parent in self.get_prerequisites(name):
                visit(parent)
            ordered.append(name)

        if concept not in self.concepts:
            return []
        visit(concept)
        return ordered[:-1]

    def get_gaps(self, concept: str, mastered: Iterable[str]) -> list[str]:
        known = set(mastered)
        return [name for name in self.get_all_prerequisites(concept) if name not in known]

    def get_learning_path(self, start: str, end: str) -> list[str]:
        """从一个已知的先修出发，给出其余需要的概念和目标。"""
        if start not in self.concepts or end not in self.concepts:
            return []
        if start == end:
            return [end]
        required = self.get_all_prerequisites(end)
        if start not in required:
            return []
        known = {*self.get_all_prerequisites(start), start}
        return [start, *(name for name in required if name not in known), end]

    def detect_topic(self, text: str) -> str | None:
        """Three local matching passes, with ambiguous matches rejected."""
        normalized = _normalized(text)
        exact = [(len(_normalized(name)), name) for name in self.concepts
                 if _normalized(name) in normalized]
        if exact:
            return self._unique_best(exact)
        multi = [(len(words), name) for name in self.concepts
                 if len(words := _words(name)) > 1 and all(word in normalized for word in words)]
        if multi:
            return self._unique_best(multi)
        scores = []
        for node in self.concepts.values():
            keywords = {_normalized(term) for term in node.keywords}
            hits = {term for term in keywords if len(term) >= 2 and term in normalized
                    and term not in {"数学", "计算", "概念", "性质", "应用", "方法"}}
            if hits:
                score = len(hits) + 0.5 * sum(word in normalized for word in _words(node.name))
                scores.append((score, node.name))
        return self._unique_best(scores)

    @staticmethod
    def _unique_best(scores: list[tuple[float, str]]) -> str | None:
        if not scores:
            return None
        highest = max(score for score, _ in scores)
        best = [name for score, name in scores if score == highest]
        return best[0] if len(best) == 1 else None

    def list_course_concepts(self, course: str) -> list[Concept]:
        """列出一个课程类别实际使用的概念，包含跨模块复用的节点。"""
        names = dict.fromkeys(
            name
            for section in self.coverage
            if section.course == course
            for name in section.concepts
        )
        return [self.concepts[name] for name in names]
