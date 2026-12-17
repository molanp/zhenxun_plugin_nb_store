import asyncio
from typing import Any

from zhenxun.services.log import logger

from .config import ANALYSIS_POLL_INTERVAL, ANALYSIS_TIMEOUT, LOG_COMMAND

CATALOG_PAGE_SIZE = 100_000

ERROR_MESSAGES = {
    "nonebot_transaction_pending": "还有插件变更等待重启生效，请重启后再试",
    "plugin_operation_in_progress": "正在处理其他插件，请稍后再试",
    "dependency_transaction_pending": "依赖环境正在修复，请稍后再试",
    "analysis_stale": "运行环境刚刚发生了变化，请重新发送命令",
    "analysis_not_found": "操作已过期，请重新发送命令",
    "nonebot_plugin_not_found": "商店中没有找到这个插件",
    "nonebot_registry_unavailable": "暂时无法连接 NoneBot 插件商店，请稍后再试",
    "plugin_configuration_required": "插件需要先填写配置项才能使用",
    "plugin_import_failed": "插件无法正常加载",
    "dependency_source_build_failed": "插件的依赖无法安装",
    "dependency_analysis_failed": "检查插件依赖时出错",
}

APPLY_MODE_MESSAGES = {
    "hot_reloaded": "已立即生效",
    "restart_pending": "重启后生效",
    "rolled_back": "之前未生效的操作已撤销",
}


class StoreError(Exception):
    pass


def _store_module():
    try:
        from zhenxun.builtin_plugins.web_ui.api.tabs.plugin_manage import (
            nonebot_store,
        )
    except ImportError as e:
        raise StoreError("当前真寻版本过旧，请更新至 v0.2.54 及以上后再使用") from e
    return nonebot_store


def describe_error(code: str | None, details: dict[str, Any] | None = None) -> str:
    code = code or ""
    if code in ERROR_MESSAGES:
        text = ERROR_MESSAGES[code]
    else:
        logger.warning(f"未识别的商店错误: {code} {details}", LOG_COMMAND)
        text = f"操作失败，请查看日志 ({code})" if code else "操作失败，请查看日志"
    if diagnostic := (details or {}).get("diagnostic"):
        text += f"\n详情: {diagnostic}"
    return text


def describe_reasons(reasons: list[dict[str, Any]] | None) -> str:
    lines = []
    for item in reasons or []:
        code = str(item.get("code") or "")
        lines.append(f"- {item.get('message') or ERROR_MESSAGES.get(code, code)}")
    return "\n".join(lines)


async def list_catalog(search: str = "", refresh: bool = False) -> list[dict[str, Any]]:
    store = _store_module()
    result = await store.list_plugins(
        search=search,
        page=1,
        page_size=CATALOG_PAGE_SIZE,
        status="all",
        plugin_type="all",
        adapter="all",
        include_incompatible=False,
        refresh=refresh,
    )
    if not result.suc:
        raise StoreError(describe_error(result.info, result.details))
    return result.data["items"]


async def _wait_analysis(store, analysis_id: str) -> dict[str, Any]:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + ANALYSIS_TIMEOUT
    while True:
        result = await store.analysis_status(analysis_id)
        if not result.suc:
            raise StoreError(describe_error(result.info, result.details))
        analysis = result.data
        if analysis.get("status") not in {"queued", "analyzing"}:
            return analysis
        if loop.time() > deadline:
            raise StoreError("检查插件依赖超时，请稍后再试")
        await asyncio.sleep(ANALYSIS_POLL_INTERVAL)


async def run_action(project_link: str, action: str) -> str:
    """执行插件操作

    参数:
        project_link: 插件 PyPI 包名
        action: install / update / uninstall

    返回:
        str: 生效方式及注意事项

    异常:
        StoreError: 操作无法完成，消息可直接发送给用户
    """
    store = _store_module()
    started = await store.analyze_plugin(
        store.AnalyzePayload(project_link=project_link, action=action)
    )
    if not started.suc:
        raise StoreError(describe_error(started.info, started.details))
    analysis = await _wait_analysis(store, started.data["analysis_id"])
    if analysis.get("status") != "ready":
        reasons = describe_reasons(analysis.get("blocked_reasons"))
        raise StoreError(f"无法完成操作:\n{reasons}" if reasons else "无法完成操作")

    plan = analysis["plan"]
    logger.debug(f"{action} {project_link} 计划: {plan}", LOG_COMMAND)
    applied = await store.apply_analysis(
        store.ApplyPayload(
            analysis_id=analysis["analysis_id"],
            confirmed=True,
            summary_revision=plan.get("summary_revision"),
        )
    )
    if not applied.suc:
        raise StoreError(describe_error(applied.info, applied.details))

    data = applied.data or {}
    lines = [APPLY_MODE_MESSAGES.get(data.get("apply_mode", ""), "操作已完成")]
    if diagnostic := data.get("diagnostic"):
        lines.append(diagnostic)
    if warnings := describe_reasons(plan.get("warnings")):
        lines.append(f"注意:\n{warnings}")
    return "\n".join(lines)
