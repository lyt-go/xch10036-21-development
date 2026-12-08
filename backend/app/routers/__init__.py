"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import resource, cross_ref, repair_intake

# 专用流程路由必须排在通用 /api/{module} 资源路由之前，
# 否则 /api/repair-intake 会被动态路径 {module} 抢先匹配。
ROUTERS = [repair_intake, resource, cross_ref]
