"""业务路由汇总：扫描证据包的专用路由需先于通用资源路由注册，避免动态路径抢先匹配。"""
from __future__ import annotations

from app.routers import evidence, resource

ROUTERS = [evidence, resource]
