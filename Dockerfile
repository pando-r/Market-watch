FROM python:3.12-slim

# PYTHONUNBUFFERED：日志实时进 docker logs，否则崩溃前那段会丢
# PYTHONDONTWRITEBYTECODE：容器是一次性的，写 .pyc 纯属浪费
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    MW_CONFIG=/data/config.yaml

WORKDIR /app

# 先只拷依赖描述，让 pip 这一层能被缓存住
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
# [tz]：slim 镜像不带系统 tzdata，而 zoneinfo 解析 "Asia/Shanghai" 需要它。
# 不加会在容器里抛 ZoneInfoNotFoundError —— 这个坑很隐蔽，因为本机跑得好好的。
RUN pip install --no-cache-dir ".[tz]"

# 非 root 运行；/data 是唯一可写的挂载点
RUN useradd --create-home --uid 1000 mw \
    && mkdir -p /data \
    && chown -R mw:mw /data
USER mw

VOLUME ["/data"]
WORKDIR /data

# 配置和 state 都在 /data 里：挂一个目录就同时拿到配置、状态和日志
ENTRYPOINT ["mw"]
CMD ["run"]
