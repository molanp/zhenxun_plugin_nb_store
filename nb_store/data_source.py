import math
from typing import Any

from zhenxun.services.log import logger
from zhenxun.utils.image_utils import BuildImage, ImageTemplate, RowStyle

from .config import LOG_COMMAND, ORDER_FIELDS
from .store_bridge import StoreError, list_catalog, run_action

STATE_LABELS = {
    "managed": "已安装",
    "update_available": "有更新",
    "external": "手动安装",
    "failed": "失败",
}

PENDING_LABELS = {
    "install": "待重启安装",
    "update": "待重启更新",
    "uninstall": "待重启卸载",
}

INSTALLED_STATES = {"managed", "update_available"}


def row_style(column: str, text: str) -> RowStyle:
    style = RowStyle()
    if column == "-":
        if text == "已安装":
            style.font_color = "#67C23A"
        elif text == "有更新" or text.startswith("待重启"):
            style.font_color = "#E6A23C"
        elif text == "失败":
            style.font_color = "#F56C6C"
    if column == "商店测试":
        style.font_color = "#67C23A" if text == "通过" else "#F56C6C"
    return style


def state_label(item: dict[str, Any]) -> str:
    if pending := item.get("pending_action"):
        return PENDING_LABELS.get(pending, pending)
    return STATE_LABELS.get(item.get("install_state", ""), "")


def version_label(item: dict[str, Any]) -> str:
    return (
        f"有更新->{item['version']}"
        if item.get("update_available")
        else item["version"]
    )


def store_tested(item: dict[str, Any]) -> str:
    failed = any(
        w.get("code") == "registry_plugin_invalid" for w in item.get("warnings", [])
    )
    return "未通过" if failed else "通过"


class StoreManager:
    @classmethod
    async def get_plugins_by_page(
        cls,
        page: int = 1,
        page_size: int = 20,
        order_by: str = "time",
        only_show_update: bool = False,
        query: str = "",
    ) -> BuildImage | str:
        if order_by not in ORDER_FIELDS:
            return f"不能按 {order_by} 排序，可以使用: {', '.join(ORDER_FIELDS)}"
        if page_size <= 0:
            return "每页项数必须大于 0"
        plugins = await list_catalog(search=query)
        if only_show_update:
            plugins = [p for p in plugins if p.get("update_available")]
        plugins.sort(
            key=lambda p: str(p.get(ORDER_FIELDS[order_by]) or "").casefold(),
            reverse=order_by == "time",
        )
        if not plugins:
            if only_show_update:
                return "所有插件都已是最新版本"
            return f"没有找到与 {query} 相关的插件" if query else "商店中暂无插件"
        total = math.ceil(len(plugins) / page_size)
        if not 0 < page <= total:
            return f"页码超出范围，共 {total} 页"
        start = (page - 1) * page_size
        return await cls.render_plugins_list(
            plugins[start : start + page_size],
            f"当前页码 {page}/{total}, 在命令后附加页码进行翻页",
        )

    @classmethod
    async def render_plugins_list(
        cls, plugin_list: list[dict[str, Any]], tip: str
    ) -> BuildImage:
        column_name = [
            "-",
            "商店测试",
            "包名",
            "名称",
            "简介",
            "作者",
            "版本",
            "上次更新时间",
        ]
        data_list = [
            [
                state_label(item),
                store_tested(item),
                item["project_link"],
                item["name"],
                item["description"],
                item["author"],
                version_label(item),
                item["time"][:19].replace("T", " "),
            ]
            for item in plugin_list
        ]
        return await ImageTemplate.table_page(
            "nb商店插件列表", tip, column_name, data_list, text_style=row_style
        )

    @classmethod
    async def find_plugin(cls, plugin_id: str) -> dict[str, Any]:
        key = plugin_id.strip().casefold()
        for item in await list_catalog():
            if key in {
                str(item.get(field) or "").casefold()
                for field in ("project_link", "name", "module_name")
            }:
                return item
        raise StoreError(f"没有找到插件 {plugin_id}，请检查包名或名称是否正确")

    @classmethod
    async def add_plugin(cls, plugin_id: str) -> str:
        plugin = await cls.find_plugin(plugin_id)
        if plugin["install_state"] in INSTALLED_STATES:
            return f"插件 {plugin['name']} 已安装，无需重复安装"
        if plugin["install_state"] == "external":
            return f"插件 {plugin['name']} 已通过其他方式（如 pip）安装，无法在这里管理"
        logger.info(f"正在安装插件 {plugin['project_link']}", LOG_COMMAND)
        result = await run_action(plugin["project_link"], "install")
        return f"插件 {plugin['name']} 安装成功，{result}"

    @classmethod
    async def remove_plugin(cls, plugin_id: str) -> str:
        plugin = await cls.find_plugin(plugin_id)
        if plugin["install_state"] not in INSTALLED_STATES:
            return f"插件 {plugin['name']} 不是通过 nb商店 安装的，无法在这里移除"
        logger.info(f"正在移除插件 {plugin['project_link']}", LOG_COMMAND)
        result = await run_action(plugin["project_link"], "uninstall")
        return f"插件 {plugin['name']} 移除成功，{result}"

    @classmethod
    async def update_plugin(cls, plugin_id: str) -> str:
        plugin = await cls.find_plugin(plugin_id)
        if plugin["install_state"] not in INSTALLED_STATES:
            return f"插件 {plugin['name']} 未安装，无法更新"
        if not plugin.get("update_available"):
            return f"插件 {plugin['name']} 已是最新版本"
        logger.info(f"正在更新插件 {plugin['project_link']}", LOG_COMMAND)
        result = await run_action(plugin["project_link"], "update")
        return f"插件 {plugin['name']} 更新成功，{result}"

    @classmethod
    async def update_all_plugin(cls) -> str:
        targets = [p for p in await list_catalog() if p.get("update_available")]
        if not targets:
            return "全部插件已是最新版本"
        success: list[str] = []
        failed: list[str] = []
        for plugin in targets:
            try:
                logger.info(f"正在更新插件 {plugin['project_link']}", LOG_COMMAND)
                result = await run_action(plugin["project_link"], "update")
                success.append(f"{plugin['name']}: {result.splitlines()[0]}")
            except StoreError as e:
                failed.append(f"{plugin['name']}: {e}")
            except Exception as e:
                logger.error(
                    f"更新插件 {plugin['project_link']} 失败", LOG_COMMAND, e=e
                )
                failed.append(f"{plugin['name']}: 出现异常，请查看日志")
        lines = [
            f"共更新 {len(targets)} 个插件，"
            f"成功 {len(success)} 个，失败 {len(failed)} 个"
        ]
        if success:
            lines.append("以下插件更新成功:\n\t- " + "\n\t- ".join(success))
        if failed:
            lines.append("以下插件更新失败:\n\t- " + "\n\t- ".join(failed))
        return "\n".join(lines)
