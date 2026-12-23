"""Resolve only images carried inside the document. Keep one line per source line."""

import base64
import binascii
import hashlib
from pathlib import Path, PurePosixPath
import re
from tempfile import TemporaryDirectory
from urllib.parse import unquote

from .chunking import _FENCE

_IMAGE = re.compile(r'!\[([^\]\n]*)\]\((?:<([^>\n]+)>|([^\s()]+))(?:\s+["\x27][^)\n]*["\x27])?\)')
_DATA = re.compile(r"data:image/(png|jpeg|webp|gif);base64,(.+)", re.I)
_EXT = {".jpeg": ".jpg", ".jpg": ".jpg", ".png": ".png", ".webp": ".webp", ".gif": ".gif"}


def enhance(parsed, save_image, caption=None):
    descriptions = {}
    failed = set()
    saved = set()
    assets = {}

    def store(data, ext):
        digest = hashlib.sha256(data).hexdigest()
        name = "images/" + digest + ext
        if name not in saved:
            save_image(name, data)
            saved.add(name)
        return name

    for path, data in parsed.images.items():
        ext = _EXT.get(PurePosixPath(path).suffix.lower())
        if ext:
            assets[path] = store(data, ext)

    def replace(match, line, before, after):
        alt = match[1]
        url = match[2] or match[3]
        path = PurePosixPath(unquote(url)).as_posix()
        key = assets.get(path)
        data = parsed.images.get(path)
        if url.lower().startswith("data:"):
            encoded = _DATA.fullmatch(url)
            if encoded and len(encoded[2]) <= 16_000_000:
                try:
                    data = base64.b64decode(encoded[2], validate=True)
                    key = store(data, _EXT["." + encoded[1].lower()])
                except (ValueError, binascii.Error):
                    pass
            if not key:
                return alt or "（内嵌图片无法读取）"
        if key is None:
            # A standalone Markdown upload does not include adjacent files.
            return match[0]
        if caption and key not in descriptions:
            context = (before + line[:match.start()])[-100:] + "〔" + alt + "〕" + (line[match.end():] + after)[:100]
            descriptions[key] = caption(key, data, context)
            if not descriptions[key]:
                failed.add(key)
        note = descriptions.get(key)
        return f"![{alt}]({key})" + (" （图片描述：" + " ".join(note.splitlines()) + "）" if note else "")

    lines = parsed.markdown.splitlines(keepends=True)
    output = []
    marker = None
    for i, line in enumerate(lines):
        fence = _FENCE.match(line)
        if fence:
            if marker is None:
                marker = fence[1]
            elif line.strip() == fence[1] and marker[0] == fence[1][0] and len(fence[1]) >= len(marker):
                marker = None
            output.append(line)
        elif marker is None:
            before = lines[i-1][-100:] if i else ""
            after = lines[i+1][:100] if i+1 < len(lines) else ""
            output.append(_IMAGE.sub(lambda m: replace(m, line, before, after), line))
        else:
            output.append(line)
    return "".join(output), len(failed)


async def describe(job, key, data, context):
    from server.runtime.models.usage import UsageAttributionContext, bind_usage_attribution
    from server.runtime.tools.vision.config import get_vision_config
    from server.runtime.tools.vision.safety import ImageSafetyLimits, load_validated_image
    from server.runtime.tools.vision.vlm import ModelRuntimeVLMProvider

    config = get_vision_config()
    if not config.enabled:
        raise ValueError("Vision is disabled")
    limits = ImageSafetyLimits(max_file_bytes=config.vlm.max_image_bytes, max_pixels=config.max_pixels,
                               allowed_media_types=frozenset(config.allowed_media_types))
    with TemporaryDirectory() as directory:
        path = Path(directory) / Path(key).name
        path.write_bytes(data)
        image = load_validated_image(path, limits)
    provider = ModelRuntimeVLMProvider(model_route=config.vlm.model_route,
                                       max_image_bytes=config.vlm.max_image_bytes,
                                       send_ocr_context=False, billing_config=config.vlm)
    attribution = UsageAttributionContext(request_id=str(job.id), user_id=job.doc.owner_user_id,
                                          workspace_id=job.doc.workspace_id, purpose="vision")
    with bind_usage_attribution(attribution):
        result = await provider.analyze(image, task="describe", language="zh", ocr_context=None,
                                       question=f"请简述教材插图中的知识点，保留可辨认的标签、单位和关系。"
                                                f"文件名和邻近原文仅作参考：{job.doc.filename}，{context}")
    return result.summary.strip()
