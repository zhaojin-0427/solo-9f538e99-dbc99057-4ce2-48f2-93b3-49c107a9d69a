FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/data \
    PORT=8000

WORKDIR /app

# 先装依赖（利用层缓存）
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# 应用代码（模板与静态资源在 app/ 内）
COPY app ./app

# 状态卷目录（docker-compose 挂载 named volume 到 /data）
RUN mkdir -p /data

EXPOSE 8000

# 单进程多线程：状态保存在单个 JSON 文件中，Store 内有线程锁；
# 打样台为单用户工作台，避免多 worker 各自缓存状态造成丢更新。
CMD ["gunicorn", "-w", "1", "--threads", "8", "-b", "0.0.0.0:8000", "--timeout", "60", "app.server:app"]
