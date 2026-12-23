"""Compatibility entry point for python -m zhishitupu."""

from server.modules.knowledge_graph.engine import MathPrerequisiteGraph as MathPrerequisiteGraph

if __name__ == "__main__":
    from server.modules.knowledge_graph.engine.__main__ import main

    main()
