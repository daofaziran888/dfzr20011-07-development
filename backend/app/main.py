"""水域生态巡护记录 后端服务入口。

启动：uvicorn app.main:app --host 127.0.0.1 --port 8000
健康检查：GET /api/health
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.routers import ROUTERS
from app.store import store

logger = logging.getLogger("watershed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """启动时幂等引导桩号16-22巡护交接演练场景；失败不阻断通用接口。"""
    try:
        from app.services.handover import handover_service

        handover_service.bootstrap_scenario()
    except Exception:  # noqa: BLE001 - 场景引导是增强能力，核心 CRUD 必须可用
        logger.exception("巡护交接场景引导失败")
    yield


app = FastAPI(title="水域生态巡护记录", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/api/health")
def health() -> dict[str, object]:
    """健康检查：确认服务已经监听、示例数据已经就绪。"""
    return {"ok": True, "app": settings.app_name, "modules": len(store.module_names())}


@app.get("/api/overview")
def overview() -> dict[str, object]:
    """运营概览：把各业务模块的待处理量汇总成看板卡片。"""
    return store.overview()


# 交接专用路由注册在前，避免 /api/handover/... 被 /api/{module}/{entry_id} 抢先匹配；
# 资源路由含 /api/{module}，必须放在 health / overview 之后注册，
# 否则固定路径会被动态路径抢先匹配。
for module in ROUTERS:
    app.include_router(module.router)
