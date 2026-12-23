import json

import pytest
from pydantic import ValidationError

from server.application.gateway.repository import GatewayRepository
from server.modules.learning.context import LearningContext
from server.runtime.prompts import global_prompt_runtime


@pytest.mark.parametrize("mode", ["practice", "review"])
def test_retired_mode_is_rejected_for_new_requests_and_read_as_explain(tmp_path, mode):
    with pytest.raises(ValidationError):
        LearningContext(mode=mode)
    repository = GatewayRepository(tmp_path / "gateway.sqlite3")
    try:
        turn, _ = repository.create_turn(
            turn_id="turn", session_id="session", workspace_id="workspace",
            user_id="student", input_text="请出一道数学题", idempotency_key=None,
            learning_context=LearningContext(),
        )
        with repository._conn:
            repository._conn.execute(
                "UPDATE gateway_turns SET learning_context_json=? WHERE turn_id=?",
                (json.dumps({"mode": mode}), turn.turn_id),
            )
        restored = repository.get_turn(turn.turn_id)
        assert restored.learning_context.mode == "explain"
        assert restored.input_text == "请出一道数学题"
        assert repository.latest_learning_state("session")[0].mode == "explain"
    finally:
        repository.close()


def test_explanation_mode_prompt_remains_available():
    assert global_prompt_runtime.render("learning.mode.explain")
    assert LearningContext(mode="socratic").mode == "socratic"
