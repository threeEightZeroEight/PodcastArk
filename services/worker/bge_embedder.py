"""真实语义 Embedding Provider（BGE-M3，OP-011 实装）。

- `BgeM3EmbeddingProvider`：加载 `BAAI/bge-m3`（1024 维，MIT，多语言），
  同时提供**文档向量**（`embed`）与**查询向量**（`embed_queries`）；BGE-M3 无需 query 前缀。
- **能力边界（如实说明，禁止冒充）**：与 `RuleEmbeddingProvider`（规则式词袋向量）属于
  **不同语义空间**，禁止混用/混比；切换模型必须**重嵌入** `vector_embeddings` 并按新模型
  重建索引（`vector_embeddings.model` 记录来源）。
- 归一化：L2 单位向量（`normalize_embeddings=True`），供 ES cosine 检索与 Spark 聚类一致使用。
- 设备：`device="auto"` 优先 CUDA、否则 CPU；实际设备记录在 `self.device`（不静默冒充 GPU）。
- 延迟加载：首次 `embed` 才载入权重；依赖缺失/加载失败 → `AnalyzerError`（可重试语义由调用方判断）。
"""
from __future__ import annotations

import logging
from typing import List, Optional

from services.worker.analyzers import AnalyzerError

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "BAAI/bge-m3"
DEFAULT_DIM = 1024
DEFAULT_CACHE_DIR = "data/models/embeddings"


def resolve_device(preference: str = "auto") -> str:
    """解析推理设备：`auto` 优先 cuda，其次 cpu；显式 cuda/gpu 不可用时回退并告警。"""
    preference = (preference or "auto").lower()
    if preference in ("auto", "cuda", "gpu"):
        try:
            import torch

            if torch.cuda.is_available():
                return "cuda"
        except Exception:  # noqa: BLE001 - torch 缺失或探测失败按 CPU 处理
            pass
        if preference in ("cuda", "gpu"):
            logger.warning("已请求 GPU 但 CUDA 不可用，回退 CPU（不影响功能，仅速度）")
        return "cpu"
    return preference


class BgeM3EmbeddingProvider:
    """BGE-M3 真实语义向量（1024 维，L2 归一化）。实现 `EmbeddingProvider` 协议。"""

    def __init__(
        self,
        *,
        model_name: str = DEFAULT_MODEL,
        dim: int = DEFAULT_DIM,
        device: str = "auto",
        cache_dir: str = DEFAULT_CACHE_DIR,
        batch_size: int = 16,
        max_length: int = 1024,
        normalize: bool = True,
    ) -> None:
        self.model = model_name
        self.dim = dim
        self.device = resolve_device(device)
        self.cache_dir = cache_dir
        self.batch_size = batch_size
        self.max_length = max_length
        self.normalize = normalize
        self._encoder = None

    @property
    def loaded(self) -> bool:
        return self._encoder is not None

    def _ensure_loaded(self) -> None:
        if self._encoder is not None:
            return
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:  # 依赖未安装：明确报错，不静默降级
            raise AnalyzerError(
                "sentence-transformers 未安装（安装可选依赖组 embedding）"
            ) from exc
        try:
            encoder = SentenceTransformer(
                self.model, cache_folder=self.cache_dir, device=self.device
            )
            encoder.max_seq_length = self.max_length
            dim_getter = getattr(encoder, "get_embedding_dimension", None) or getattr(
                encoder, "get_sentence_embedding_dimension"
            )
            actual = dim_getter()
        except Exception as exc:  # noqa: BLE001 - 权重缺失/网络/设备错误统一可重试
            raise AnalyzerError(f"BGE-M3 加载失败：{type(exc).__name__}: {exc}") from exc
        if actual != self.dim:
            raise AnalyzerError(f"BGE-M3 维度不符：期望 {self.dim}，实际 {actual}")
        self._encoder = encoder

    def embed(self, texts: List[str]) -> List[List[float]]:
        """文档向量。"""
        return self._encode(texts)

    def embed_queries(self, texts: List[str]) -> List[List[float]]:
        """查询向量（BGE-M3 与文档同分布，无 instruction 前缀）。"""
        return self._encode(texts)

    def _encode(self, texts: List[str]) -> List[List[float]]:
        items = [text if text else " " for text in texts]
        if not items:
            return []
        self._ensure_loaded()
        try:
            vectors = self._encoder.encode(
                items,
                batch_size=self.batch_size,
                normalize_embeddings=self.normalize,
                convert_to_numpy=True,
                show_progress_bar=False,
            )
        except Exception as exc:  # noqa: BLE001
            raise AnalyzerError(f"BGE-M3 推理失败：{type(exc).__name__}") from exc
        return [[float(value) for value in vector] for vector in vectors]