# PodcastArk 应用镜像（api / worker 共用）
# 构建上下文 = 仓库根：docker build -f services/Dockerfile -t podcastark-app:dev .
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON_PREFERENCE=system \
    PATH=/opt/venv/bin:$PATH

RUN pip install --no-cache-dir uv

WORKDIR /app

# 先复制依赖清单以利用构建缓存
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
# 注：embedding（BGE-M3 语义检索）需 CPU-only torch + sentence-transformers。
# 依 PyPI 默认会拉 CUDA 版 torch（~2.5G，构建极慢/易超时），须经
# https://download.pytorch.org/whl/cpu 安装 CPU 版；当前未默认纳入镜像。

# 复制运行所需代码（显式列出，避免打入 data/.venv）
COPY packages/ ./packages/
COPY services/ ./services/
COPY jobs/ ./jobs/
COPY scripts/ ./scripts/

# 默认启动 API；worker 由 compose 覆盖 command
EXPOSE 8000
CMD ["uvicorn", "services.api.app.main:app", "--host", "0.0.0.0", "--port", "8000"]