import nonebot

from zhenxun.services.log import logger

from .config import LEGACY_PLUGIN_FOLDER, LOG_COMMAND


def _managed_modules() -> set[str]:
    try:
        from zhenxun.services.nonebot_store.storage import load_manifest

        plugins = load_manifest().get("plugins", {}).values()
    except Exception:
        return set()
    return {str(p.get("module_name")) for p in plugins if p.get("module_name")}


def load_legacy_plugins() -> None:
    if not LEGACY_PLUGIN_FOLDER.is_dir():
        return
    modules = sorted(
        item.name
        for item in LEGACY_PLUGIN_FOLDER.iterdir()
        if item.is_dir() and (item / "__init__.py").exists()
    )
    if not modules:
        return
    managed = _managed_modules()
    if migrated := [m for m in modules if m in managed]:
        logger.warning(
            f"以下插件已由托管商店安装，已跳过旧目录中的副本，可删除: {migrated}",
            LOG_COMMAND,
        )
    if pending := [m for m in modules if m not in managed]:
        logger.warning(
            f"{LEGACY_PLUGIN_FOLDER} 中的插件由旧版 nb商店 安装: {pending}，"
            "请使用 `添加nb插件` 重新安装后删除旧目录",
            LOG_COMMAND,
        )
        for module in pending:
            try:
                nonebot.load_plugin(LEGACY_PLUGIN_FOLDER / module)
            except Exception as e:
                logger.error(f"加载旧插件 {module} 失败", LOG_COMMAND, e=e)
