"""Embedding 环境诊断（GPU/CPU 可复现性检查）。

输出：Python / PyTorch 版本、CUDA 构建与可用性、GPU 名称、**实际推理设备**、向量维度、归一化检查。
**不打印任何密钥或环境变量值**（仅读取非敏感的 EMBEDDING_* 配置项）。

用法：
  python scripts/embedding_doctor.py                 # 完整诊断（含加载模型与一次真实推理）
  python scripts/embedding_doctor.py --no-load       # 仅环境探测（不加载模型、不联网）
  python scripts/embedding_doctor.py --device cpu    # 强制 CPU 验证 fallback
  python scripts/embedding_doctor.py --json          # 机器可读输出

退出码：0=诊断完成且推理成功；2=依赖缺失；3=模型加载/推理失败；4=归一化检查未通过。
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import sys
from pathlib import Path
from typing import Dict, Optional, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.worker.bge_embedder import (
    DEFAULT_CACHE_DIR,
    DEFAULT_DIM,
    DEFAULT_MODEL,
    resolve_device,
)

NORM_TOLERANCE = 1e-3


def _torch_info() -> Dict:
    try:
        import torch
    except Exception as exc:  # noqa: BLE001
        return {"torch": None, "error": type(exc).__name__}
    cuda_available = bool(torch.cuda.is_available())
    return {
        "torch": torch.__version__,
        "cuda_build": torch.version.cuda,
        "cuda_available": cuda_available,
        "device_count": torch.cuda.device_count(),
        "device_name": torch.cuda.get_device_name(0) if cuda_available else None,
    }


def _st_version():
    try:
        import sentence_transformers as st

        return st.__version__
    except Exception:  # noqa: BLE001
        return None


def _normalize_check(vector) -> float:
    total = sum(float(v) * float(v) for v in vector) ** 0.5
    return round(total, 6)


def run_diagnosis(*, model: str, dim: int, device: str, cache_dir: str, load: bool) -> Dict:
    result: Dict = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "model": model,
        "expected_dim": dim,
        "sentence_transformers": _st_version(),
        "requested_device": device,
    }
    result.update(_torch_info())
    result["resolved_device"] = resolve_device(device)

    if not load:
        return result

    from services.worker.analyzers import AnalyzerError

    from services.worker.bge_embedder import BgeM3EmbeddingProvider

    provider = BgeM3EmbeddingProvider(
        model_name=model, dim=dim, device=device, cache_dir=cache_dir
    )
    try:
        sample = "PodcastArk embedding diagnostic sentence."
        vectors = provider.embed([sample])
    except AnalyzerError as exc:
        result["load_error"] = str(exc)
        return result
    result["actual_device"] = provider.device
    result["dim"] = len(vectors[0])
    result["norm"] = _normalize_check(vectors[0])
    return result


def _print_text(result: Dict) -> None:
    rows = [
        ("python", result.get("python")),
        ("platform", result.get("platform")),
        ("model", result.get("model")),
        ("sentence_transformers", result.get("sentence_transformers")),
        ("torch", result.get("torch")),
        ("cuda_build", result.get("cuda_build")),
        ("cuda_available", result.get("cuda_available")),
        ("gpu_name", result.get("device_name")),
        ("requested_device", result.get("requested_device")),
        ("resolved_device", result.get("resolved_device")),
        ("actual_device", result.get("actual_device")),
        ("dim", result.get("dim")),
        ("norm", result.get("norm")),
    ]
    width = max(len(k) for k, _ in rows)
    for key, value in rows:
        if value is not None:
            print(f"{key:<{width}} : {value}")
    if result.get("load_error"):
        print(f"{'load_error':<{width}} : {result['load_error']}")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="embedding_doctor", description=__doc__)
    parser.add_argument("--model", default=os.environ.get("EMBEDDING_MODEL") or DEFAULT_MODEL)
    parser.add_argument("--dim", type=int, default=int(os.environ.get("EMBEDDING_DIM") or DEFAULT_DIM))
    parser.add_argument("--device", default=os.environ.get("EMBEDDING_DEVICE") or "auto")
    parser.add_argument("--cache-dir", default=os.environ.get("EMBEDDING_CACHE_DIR") or DEFAULT_CACHE_DIR)
    parser.add_argument("--no-load", dest="load", action="store_false")
    parser.add_argument("--json", action="store_true")
    parser.set_defaults(load=True)
    args = parser.parse_args(argv)

    result = run_diagnosis(
        model=args.model, dim=args.dim, device=args.device, cache_dir=args.cache_dir, load=args.load
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        _print_text(result)

    if result.get("torch") is None:
        return 2
    if "load_error" in result:
        return 3
    if args.load:
        norm = result.get("norm")
        if norm is None or abs(norm - 1.0) > NORM_TOLERANCE:
            return 4
    return 0


if __name__ == "__main__":
    raise SystemExit(main())