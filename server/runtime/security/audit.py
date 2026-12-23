import hashlib
import logging

logger = logging.getLogger(__name__)


def record(stage: str, reason: str, text: str) -> None:
    digest = hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()
    logger.warning("Security control stage=%s reason=%s digest=%s", stage, reason, digest)
