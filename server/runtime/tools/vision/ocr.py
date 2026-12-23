"""RapidOCR adapter: local ONNX OCR behind the vision provider protocol.

The PP-OCRv6 Medium ONNX models cover Chinese and English mixed text, so the
``language`` parameter is recorded on results for traceability but does not
switch model weights.  Inference is CPU-bound and runs off the event loop via
``asyncio.to_thread``.

``retry_low_confidence_once`` is implemented as a single 2x upscale retry:
small text is the dominant cause of low-confidence OCR, and line-level angle
classification is already enabled in the engine, making rotation retries
redundant.  Bounding boxes are always mapped back to the original (EXIF-rotated)
image coordinate space regardless of internal downscale/upscale.
"""

from __future__ import annotations

from server.infrastructure.config.paths import PROJECT_ROOT
import asyncio
import threading
from collections.abc import Callable
from pathlib import Path
from statistics import fmean
from time import perf_counter
from typing import Any

import cv2
import numpy as np

from server.runtime.tools.vision.contracts import (
    BoundingBox,
    ImageAsset,
    ImageLanguage,
    OCRBlock,
    OCRResult,
    VisionError,
    VisionErrorCode,
)
from server.runtime.tools.vision.imaging import decode_bgr, downscale_to
from server.infrastructure.logging.logger import get_logger

_UPSCALE_FACTOR = 2
_MODEL_DIR = PROJECT_ROOT / ".data" / "models" / "rapidocr"
_DETECTION_MODEL = "PP-OCRv6_det_medium"
_RECOGNITION_MODEL = "PP-OCRv6_rec_medium"
logger = get_logger("nlp_agent.tools.vision.ocr")
_shared_engine: Any = None
_shared_engine_lock = threading.Lock()


class _SerializedEngine:
    """RapidOCR has mutable inference state; share weights, serialize calls."""

    def __init__(self, engine: Any) -> None:
        self.engine = engine
        self.lock = threading.Lock()

    def __call__(self, array: np.ndarray) -> Any:
        with self.lock:
            return self.engine(array)


def _default_engine_factory() -> Any:
    global _shared_engine
    with _shared_engine_lock:
        if _shared_engine is None:
            _shared_engine = _SerializedEngine(_create_engine())
        return _shared_engine


def preload_ocr() -> None:
    """Load and warm the process-wide OCR engine before accepting chat requests."""
    _default_engine_factory()


def _create_engine() -> Any:
    try:
        from rapidocr import EngineType, LangDet, LangRec, ModelType, OCRVersion, RapidOCR
    except ImportError as error:
        raise VisionError(
            VisionErrorCode.PROVIDER_UNAVAILABLE,
            "OCR 依赖 rapidocr 或 onnxruntime 未安装",
        ) from error
    try:
        _MODEL_DIR.mkdir(parents=True, exist_ok=True)
        started = perf_counter()
        engine = RapidOCR(params={
            "Global.model_root_dir": str(_MODEL_DIR),
            "Global.max_side_len": 4096,
            "Det.engine_type": EngineType.ONNXRUNTIME,
            "Det.ocr_version": OCRVersion.PPOCRV6,
            "Det.lang_type": LangDet.CH,
            "Det.model_type": ModelType.MEDIUM,
            # Avoid expanding narrow screenshots to thousands of pixels on CPU.
            "Det.limit_type": "max",
            "Det.limit_side_len": 1536,
            "Rec.engine_type": EngineType.ONNXRUNTIME,
            "Rec.ocr_version": OCRVersion.PPOCRV6,
            "Rec.lang_type": LangRec.CH,
            "Rec.model_type": ModelType.MEDIUM,
            "Cls.engine_type": EngineType.ONNXRUNTIME,
            "Cls.ocr_version": OCRVersion.PPOCRV4,
            "Cls.model_type": ModelType.MOBILE,
            "EngineConfig.onnxruntime.use_cuda": False,
            "EngineConfig.onnxruntime.intra_op_num_threads": 4,
            "EngineConfig.onnxruntime.inter_op_num_threads": 1,
        })
        # 新版 RapidOCR 在首次推理时才加载各阶段的权重。
        sample = np.full((100, 400, 3), 255, dtype=np.uint8)
        cv2.putText(sample, "OCR 123", (20, 65), cv2.FONT_HERSHEY_SIMPLEX,
                    1.5, (0, 0, 0), 2)
        output = engine(sample)
        if not getattr(output, "txts", None):
            raise RuntimeError("OCR model warmup returned no recognized text")
        logger.info("ocr_models_loaded", detection_model=_DETECTION_MODEL,
                    recognition_model=_RECOGNITION_MODEL, engine="onnxruntime-cpu",
                    elapsed_ms=round((perf_counter() - started) * 1000))
        return engine
    except Exception as error:
        logger.warning("ocr_model_initialization_failed", error_type=type(error).__name__, exc_info=True)
        raise VisionError(
            VisionErrorCode.PROVIDER_UNAVAILABLE,
            "OCR 引擎初始化失败",
        ) from error


class RapidOCRProvider:
    """Lazy RapidOCR engine behind the ``OCRProvider`` protocol."""

    id = "rapidocr"

    def __init__(
        self,
        *,
        confidence_threshold: float = 0.75,
        auto_rotate: bool = True,
        max_dimension: int = 4096,
        retry_low_confidence_once: bool = True,
        engine_factory: Callable[[], Any] | None = None,
    ) -> None:
        if not 0 <= confidence_threshold <= 1:
            raise ValueError("confidence_threshold must be between 0 and 1")
        if max_dimension <= 0:
            raise ValueError("max_dimension must be positive")
        self.confidence_threshold = confidence_threshold
        self.auto_rotate = auto_rotate
        self.max_dimension = max_dimension
        self.retry_low_confidence_once = retry_low_confidence_once
        self._engine_factory = engine_factory or _default_engine_factory
        self._engine: Any = None
        self._engine_lock = threading.Lock()

    async def extract(self, image: ImageAsset, *, language: ImageLanguage) -> OCRResult:
        try:
            return await asyncio.to_thread(self._extract_sync, image, language)   # 调用 _extract_sync() 方法进行真正的识别
        except VisionError:
            raise
        except Exception as error:
            raise VisionError(
                VisionErrorCode.PROVIDER_UNAVAILABLE,
                "OCR 引擎执行失败",
            ) from error

    def _engine_instance(self) -> Any:
        with self._engine_lock:
            if self._engine is None:
                self._engine = self._engine_factory()
            return self._engine

    def _extract_sync(self, image: ImageAsset, language: ImageLanguage) -> OCRResult:
        engine = self._engine_instance()    # 获取 OCR 模型
        started = perf_counter()
        array, ratio = self._decode(image)    # 对图片进行预处理
        entries = self._run(engine, array)    # 执行 OCR 识别
        if self._should_retry(entries, array):   # 判断识别结果是否需要重试
            upscaled = cv2.resize(
                array, None,
                fx=_UPSCALE_FACTOR, fy=_UPSCALE_FACTOR,
                interpolation=cv2.INTER_CUBIC,
            )
            retry_entries = self._run(engine, upscaled)
            if self._mean_confidence(retry_entries) > self._mean_confidence(entries):
                entries, ratio = retry_entries, ratio * _UPSCALE_FACTOR
        result = self._to_result(entries, ratio, language)
        logger.info("ocr_inference_completed", detection_model=_DETECTION_MODEL,
                    recognition_model=_RECOGNITION_MODEL,
                    elapsed_ms=round((perf_counter() - started) * 1000),
                    confidence=result.confidence, block_count=len(result.blocks))
        return result

    def _decode(self, image: ImageAsset) -> tuple[np.ndarray, float]:
        array = decode_bgr(image.data, auto_rotate=self.auto_rotate)
        return downscale_to(array, self.max_dimension)

    # 假设第一次识别出来的平均置信度只有 0.60，低于预设的 0.75。
    #
    # 如果图片尺寸允许，就将图片放大两倍，再识别一次。
    #
    # 假设第二次置信度为 0.90，就采用第二次结果。
    def _should_retry(self, entries: list, array: np.ndarray) -> bool:
        if not self.retry_low_confidence_once:
            return False
        height, width = array.shape[:2]
        if max(height, width) * _UPSCALE_FACTOR > self.max_dimension:
            return False
        return self._mean_confidence(entries) < self.confidence_threshold

    @staticmethod
    def _run(engine: Any, array: np.ndarray) -> list:
        output = engine(array)
        boxes, texts, scores = output.boxes, output.txts, output.scores
        if boxes is None and texts is None and scores is None:
            return []
        if boxes is None or texts is None or scores is None:
            raise ValueError("OCR output is missing boxes, texts or scores")
        return list(zip(boxes, texts, scores, strict=True))

    @staticmethod
    def _mean_confidence(entries: list) -> float:
        if not entries:
            return 0.0
        return fmean(float(entry[2]) for entry in entries)

    @staticmethod
    def _to_result(
        entries: list, ratio: float, language: ImageLanguage
    ) -> OCRResult:
        blocks: list[OCRBlock] = []
        for index, (points, text, score) in enumerate(entries):
            xs = [float(point[0]) for point in points]
            ys = [float(point[1]) for point in points]
            block = OCRBlock(
                block_id=f"block-{index + 1}",
                text=str(text),
                bbox=BoundingBox(
                    x=max(0, round(min(xs) / ratio)),
                    y=max(0, round(min(ys) / ratio)),
                    width=max(1, round((max(xs) - min(xs)) / ratio)),
                    height=max(1, round((max(ys) - min(ys)) / ratio)),
                ),
                confidence=max(0.0, min(1.0, float(score))),
                language=language,
            )
            blocks.append(block)
        return OCRResult(
            text="\n".join(block.text for block in blocks if block.text),
            blocks=blocks,
            language=language,
            confidence=fmean(b.confidence for b in blocks) if blocks else None,
        )
