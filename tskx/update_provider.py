# -*- coding: utf-8 -*-
"""TSKX 的更新范围、下载清单元数据与官方版本检查。"""

from __future__ import annotations

from typing import Any

from core.game_update_contract import (
    UpdateContext,
    UpdateMode,
    base_item,
    readable_error,
    short_version,
    timeout_opener,
)

from games.tskx.module import CDN, MANIFEST_RULES_VERSION


MODES = (
    UpdateMode(
        id="light",
        label="基础资料",
        description="只取角色头像与剧情章节脚本,刷新角色名册和剧情列表;不含语音、立绘与 Cutin。",
    ),
    UpdateMode(
        id="full",
        label="完整资源",
        description="全范围更新,包含剧情、语音、立绘、SD 等全部资源。",
    ),
)


class TskxUpdateProvider:
    """TSKX 的更新 provider。"""

    modes = MODES
    uses_manifest = True
    manifest_rules_version = MANIFEST_RULES_VERSION
    light_payload = {
        "prefixes": [
            "Assets/AssetBundles/Sprites/Chara/",
            "Assets/Adventure/",
        ],
    }

    def default_manifest_cdn(self) -> str:
        """TSKX 的下载清单固定走官方 bundle CDN。"""
        return CDN

    def check(self, ctx: UpdateContext) -> dict[str, Any]:
        """通过官方双 catalog 的内容身份检查 TSKX 更新。"""
        current_version = str(ctx.pointer.get("source_asset_version") or "")
        try:
            from collector.fetch import no_proxy_opener
            from games.tskx import module as tskx_module

            active_opener = ctx.opener if ctx.opener is not None else no_proxy_opener()
            active_opener = timeout_opener(active_opener, ctx.network_timeout)
            snapshot = tskx_module.MODULE.fetch_snapshot(
                ctx.cdn or tskx_module.CDN,
                ctx.catalog_cache_root,
                active_opener,
                refresh=ctx.refresh,
            )
            latest_version = tskx_module.MODULE.asset_version(
                snapshot["main_bytes"], snapshot["sound_bytes"]
            )
            if not isinstance(latest_version, str) or not latest_version:
                raise ValueError("官方清单未生成有效资源版本")
        except Exception as exc:  # noqa: BLE001 - 更新检查失败只影响该游戏状态
            return base_item(
                "tskx",
                ctx.name,
                True,
                "unknown",
                ctx.checked_at,
                current_version=short_version(current_version),
                title="暂时无法检查更新",
                reason=f"检查官方清单失败：{readable_error(exc)}",
            )

        if latest_version == current_version:
            return base_item(
                "tskx",
                ctx.name,
                True,
                "current",
                ctx.checked_at,
                current_version=short_version(current_version),
                latest_version=short_version(latest_version),
                title="已是最新",
                notes="当前资源版本与官方清单一致。",
            )
        return base_item(
            "tskx",
            ctx.name,
            True,
            "available",
            ctx.checked_at,
            current_version=short_version(current_version),
            latest_version=short_version(latest_version),
            title="有更新",
            notes=(
                "启动时会自动更新基础资料(角色头像与剧情章节脚本);"
                "语音、立绘等完整资源可在本页手动下载。"
            ),
            applyable=True,
        )


PROVIDER = TskxUpdateProvider()
