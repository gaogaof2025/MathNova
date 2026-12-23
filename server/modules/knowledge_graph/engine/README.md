# zhishitupu · 小学、初中和高中数学知识图谱

从 `MathNova` 项目根目录使用本包。小学按 1–2、3–4、5–6 年级三个学段组织，初中按 7–9 年级学段组织。高中统一为一个课程类别，覆盖必修、选择性必修和 A–E 类选修知识点。选修 E 类的地方和校本课程以课标列出的专题与示例作为范围。各组的课标页码、内容要求摘要和对应知识点可见 [课标覆盖清单](coverage.md)。

## 快速查询

```python
from server.modules.knowledge_graph.engine import MathPrerequisiteGraph

graph = MathPrerequisiteGraph()

target = graph.detect_topic("我想学异分母分数加减法")
print(graph.get_concept(target))
print(graph.get_prerequisites(target))
print(graph.get_all_prerequisites(target))
print(graph.get_gaps(target, ["通分"]))
print(graph.get_learning_path("通分", target))
```

`get_prerequisites()` 查直接先修。`get_all_prerequisites()` 沿图继续查询，返回按依赖排序的全部先修。`get_gaps()` 只扣除显式传入的掌握记录。`get_learning_path(start, end)` 把起点及其基础视为已经具备，返回从起点到目标及所需补充的其他基础。路径的起点须为目标本身或它的一个先修概念。

```powershell
python -m zhishitupu
python -m zhishitupu --target "一元二次不等式" --mastered "二次函数的图象与性质"
python -m unittest discover -s zhishitupu/tests -v
```

## 数据和来源

- `Concept` 沿用 `name`、`difficulty`、`topic_area`、`description`、`learning_time_minutes`、`keywords` 六个字段。`add_prerequisite(目标, 先修)` 的两个端点使用规范名称，课程分类可通过 `list_course_concepts(课程名)` 查询。名称是节点键，重复使用同一概念时引用已有名称。
- `curriculum/` 下的 primary.txt、middle.txt、high_school_all.txt 每行记录一个知识点，字段依次为名称、难度代码、建议分钟、学习目标、别名与直接先修。字段用竖线分隔，别名与多项先修用英文分号分隔。课标分组、课程归属、页码和要求摘要单独保存在 `course_sections.json`，新增节点时同步登记对应课程分组。
- 课标用于确定学习范围，先修边由图谱作者按实际教学依赖整理。时间是单项练习的参考分钟数，难度指理解或完成该能力的复杂度。国家课标以学段或模块为粒度，因此本包也按此标注。多项编号在覆盖清单中可共同对应一组可检查的知识点。
- `python -X utf8 -m zhishitupu --coverage` 可输出与数据同步的 Markdown 覆盖清单。
