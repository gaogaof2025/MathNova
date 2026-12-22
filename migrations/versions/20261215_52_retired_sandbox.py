"""Keep retired execution records from blocking account and session deletion."""

from hashlib import sha256

import sqlalchemy as sa
from alembic import op


revision = "20261215_52_retired_sandbox"
down_revision = "20261210_51_session_files"
branch_labels = None
depends_on = None


# Preserve existing records. Only change what happens when the referenced
# account, session, workspace or execution is later deleted through normal use.
_LINKS = {
    "nlp_sandbox_environments": {
        ("owner_user_id",): "RESTRICT",
    },
    "nlp_sandbox_leases": {
        ("user_id",): "RESTRICT",
        ("auth_session_id",): "RESTRICT",
        ("workspace_id",): "RESTRICT",
        ("environment_id", "user_id"): "NO ACTION",
    },
    "nlp_sandbox_executions": {
        ("environment_id",): "RESTRICT",
        ("owner_user_id",): "RESTRICT",
        ("workspace_id",): "RESTRICT",
        ("environment_id", "owner_user_id"): "NO ACTION",
    },
    "nlp_sandbox_artifacts": {
        ("owner_user_id",): "RESTRICT",
        ("execution_id", "owner_user_id"): "NO ACTION",
    },
}

# Alembic's SQL-only mode cannot reflect the live schema. Use the foreign keys
# emitted by the original Alembic revision for a database created from SQL.
_HISTORICAL_KEYS = {
    "nlp_sandbox_environments": (
        ("owner_user_id", "nlp_users", "fk_nlp_sandbox_environments_owner_user_id_nlp_users"),
    ),
    "nlp_sandbox_leases": (
        ("user_id", "nlp_users", "fk_nlp_sandbox_leases_user_id_nlp_users"),
        ("auth_session_id", "nlp_sessions", "fk_nlp_sandbox_leases_auth_session_id_nlp_sessions"),
        ("workspace_id", "nlp_workspaces", "fk_nlp_sandbox_leases_workspace_id_nlp_workspaces"),
        ("environment_id,user_id", "nlp_sandbox_environments", "fk_nlp_sandbox_leases_environment_owner"),
    ),
    "nlp_sandbox_executions": (
        ("environment_id", "nlp_sandbox_environments", "fk_nlp_sandbox_executions_environment_id_nlp_sandbox_env_59dd"),
        ("owner_user_id", "nlp_users", "fk_nlp_sandbox_executions_owner_user_id_nlp_users"),
        ("workspace_id", "nlp_workspaces", "fk_nlp_sandbox_executions_workspace_id_nlp_workspaces"),
        ("environment_id,owner_user_id", "nlp_sandbox_environments", "fk_nlp_sandbox_executions_environment_owner"),
    ),
    "nlp_sandbox_artifacts": (
        ("owner_user_id", "nlp_users", "fk_nlp_sandbox_artifacts_owner_user_id_nlp_users"),
        ("execution_id,owner_user_id", "nlp_sandbox_executions", "fk_nlp_sandbox_artifacts_execution_owner"),
    ),
}


def _constraint_name(table: str, columns: tuple[str, ...], action: str) -> str:
    fingerprint = sha256(f"{table}:{','.join(columns)}:{action}".encode()).hexdigest()[:20]
    return f"fk_retired_execution_{fingerprint}"


def _offline_keys(table: str, *, retiring: bool):
    for source, target, original_name in _HISTORICAL_KEYS[table]:
        columns = tuple(source.split(","))
        previous = _LINKS[table][columns] if retiring else "CASCADE"
        yield {
            "name": original_name if retiring else _constraint_name(table, columns, previous),
            "constrained_columns": columns,
            "referred_table": target,
            "referred_columns": ("id", "owner_user_id") if len(columns) == 2 else ("id",),
            "options": {"ondelete": previous},
        }


def _set_delete_actions(*, retiring: bool) -> None:
    bind = op.get_bind()
    schema = None if op.get_context().as_sql else sa.inspect(bind)
    quote = bind.dialect.identifier_preparer.quote_identifier
    for table, links in _LINKS.items():
        changes = []
        keys = schema.get_foreign_keys(table) if schema is not None else _offline_keys(table, retiring=retiring)
        for key in keys:
            columns = tuple(key["constrained_columns"])
            if columns not in links:
                continue
            action = "CASCADE" if retiring else links[columns]
            if key["options"].get("ondelete", "NO ACTION") == action:
                continue
            # Validated MySQL table copies require a distinct constraint name
            # of at most 64 characters, even when replacing an existing link.
            new_name = _constraint_name(table, columns, action)
            source = ", ".join(map(quote, columns))
            destination = ", ".join(map(quote, key["referred_columns"]))
            changes.append(f"DROP FOREIGN KEY {quote(key['name'])}")
            changes.append(
                f"ADD CONSTRAINT {quote(new_name)} FOREIGN KEY ({source}) "
                f"REFERENCES {quote(key['referred_table'])} ({destination}) ON DELETE {action}"
            )
        if changes:
            op.execute(f"ALTER TABLE {quote(table)} " + ", ".join(changes))


def upgrade() -> None:
    _set_delete_actions(retiring=True)


def downgrade() -> None:
    _set_delete_actions(retiring=False)
