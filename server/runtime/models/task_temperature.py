"""Sampling configuration for independent auxiliary model calls."""

from server.infrastructure.config.task_temperatures import UtilityTaskTemperatures


def task_temperature(task: str) -> float:
    from server.infrastructure.config.settings import settings

    config = UtilityTaskTemperatures.model_validate(
        settings._config.get("utility_task_temperatures", {})
    )
    return getattr(config, task)
