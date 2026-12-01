"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。

交接专用路由必须先于通用资源路由注册：/api/handover/... 下的多级路径
不能被 /api/{module}/{entry_id}（entry_id 为 int）抢先匹配成 422。
"""
from __future__ import annotations

from app.routers import handover, resource

ROUTERS = [handover, resource]
