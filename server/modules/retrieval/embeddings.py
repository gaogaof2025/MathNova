"""Convert saved learning-document chunks to dense text embeddings."""

import asyncio
import logging
import math

import httpx

from server.infrastructure.network.outbound import OutboundNetworkPolicy

from .embedding_repository import MODEL, EmbeddingRepository
from .repository import LostClaim


logger = logging.getLogger(__name__)
DIMENSIONS = 1024
BATCH_SIZE = 10
API_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1/embeddings"


class EmbeddingError(ValueError):
    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


def embed(client: httpx.Client, api_key: str, inputs: list[str]) -> list[list[float]]:
    if not api_key:
        raise EmbeddingError("请在后端配置 NLP_AGENT_RAG_EMBEDDING_API_KEY 或 QWEN_API_KEY")
    try:
        response = client.post(
            API_URL, headers={"Authorization": "Bearer " + api_key},
            json={"input": inputs, "model": MODEL, "dimensions": DIMENSIONS, "encoding_format": "float"},
        )
    except httpx.RequestError as error:
        raise EmbeddingError("暂时无法连接百炼向量服务", retryable=True) from error

    status = response.status_code
    if status in (401, 403):
        raise EmbeddingError("百炼未授权向量化，请检查向量化 API Key 和模型权限")
    if status == 429 or status >= 500:
        raise EmbeddingError("百炼向量服务繁忙或额度受限", retryable=True)
    if not response.is_success:
        raise EmbeddingError(f"百炼向量服务拒绝了请求（HTTP {status}）")

    try:
        by_index = {}
        for item in response.json()["data"]:
            index, vector = item["index"], item["embedding"]
            if type(index) is not int or not 0 <= index < len(inputs) or index in by_index:
                raise ValueError("Unexpected embedding index")
            if (not isinstance(vector, list) or len(vector) != DIMENSIONS
                    or any(type(value) not in (int, float) or not math.isfinite(value)
                           or abs(value) > 3.4028234e38 for value in vector)
                    or not any(vector)):
                raise ValueError("Unexpected embedding values")
            by_index[index] = vector
        return [by_index[index] for index in range(len(inputs))]
    except (ValueError, KeyError, TypeError, OverflowError) as error:
        raise EmbeddingError("百炼返回的向量数量、顺序或维度无效", retryable=True) from error


class EmbeddingWorker:
    def __init__(self, engine, api_key: str):
        self.jobs = EmbeddingRepository(engine)
        self.api_key = api_key.strip()

    def _process_one_batch(self, client: httpx.Client) -> bool:
        job = self.jobs.claim()
        if job is None:
            return False
        try:
            chunks = self.jobs.missing_chunks(job, BATCH_SIZE)
            vectors = embed(client, self.api_key, [chunk.content for chunk in chunks]) if chunks else []
            self.jobs.save(job, MODEL, zip(chunks, vectors, strict=True))
        except LostClaim:
            pass
        except Exception as error:
            logger.warning("RAG embeddings for %s failed (%s)", job.version_id, type(error).__name__)
            message = str(error) if isinstance(error, EmbeddingError) else "保存向量失败，请检查后端日志后重试"
            retryable = not isinstance(error, EmbeddingError) or error.retryable
            try:
                self.jobs.fail(job, message, retryable=retryable and job.attempts < 3)
            except LostClaim:
                pass
        return True

    async def run(self, stop: asyncio.Event) -> None:
        proxy = OutboundNetworkPolicy.from_environment().proxy_for_url(API_URL)
        with httpx.Client(timeout=httpx.Timeout(30, connect=8), trust_env=False, proxy=proxy) as client:
            while not stop.is_set():
                try:
                    if await asyncio.to_thread(self._process_one_batch, client):
                        continue
                except Exception as error:
                    logger.warning("RAG embedding worker unavailable (%s)", type(error).__name__)
                try:
                    await asyncio.wait_for(stop.wait(), timeout=4)
                except TimeoutError:
                    pass
