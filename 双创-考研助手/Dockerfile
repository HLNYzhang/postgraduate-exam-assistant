# ============================================
# 智学伴 · 考研学习助手 - Docker 部署
# ============================================
# 构建：
#   docker-compose build
# 启动：
#   docker-compose up -d
# 访问：
#   http://localhost:8000
# ============================================

FROM python:3.9-slim

WORKDIR /app

# 安装系统依赖
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# 复制依赖文件并安装 Python 包
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 复制项目文件
COPY backend/ /app/backend/
COPY index*.html /app/
COPY users.txt /app/

# 创建数据目录
RUN mkdir -p /app/data/pdf /app/data/ppt /app/backend/data

# 暴露端口
EXPOSE 8000

# 健康检查
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD python -c "import requests; requests.get('http://localhost:8000/health')" || exit 1

# 启动命令
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
