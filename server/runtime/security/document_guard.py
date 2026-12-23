import hashlib
import json
from .audit import record
from .detector import allowed
from .rules import Verdict, input_verdict, output_verdict


def document_text(filename, heading, content):
    return json.dumps({"filename": filename, "heading": heading, "content": content}, ensure_ascii=False)


def document_digest(filename, heading, content):
    return hashlib.sha256(document_text(filename, heading, content).encode("utf8")).hexdigest()


def document_verdict(filename, heading, content):
    value = document_text(filename, heading, content)
    if output_verdict(value) == Verdict.BLOCKED:
        return Verdict.BLOCKED
    return input_verdict(value, document=True)


async def approve_document(filename, heading, content):
    verdict = document_verdict(filename, heading, content)
    if verdict == Verdict.CLEAR:
        return True
    value = document_text(filename, heading, content)
    if verdict == Verdict.SUSPICIOUS and await allowed("document", value):
        return True
    record("document", verdict.value, value)
    return False


async def filter_candidates(candidates):
    safe = []
    for hit in candidates:
        if await approve_document(hit.filename, hit.heading_path, hit.content):
            safe.append(hit)
    return safe
