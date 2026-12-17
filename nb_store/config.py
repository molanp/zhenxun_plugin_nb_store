from pathlib import Path

LEGACY_PLUGIN_FOLDER = Path() / "nonebot_plugins"
"""1.x 版本的插件安装目录"""

LOG_COMMAND = "nb商店"

ORDER_FIELDS = {
    "time": "time",
    "name": "name",
    "author": "author",
    "version": "version",
    "project_link": "project_link",
    "module_name": "module_name",
}

ANALYSIS_TIMEOUT = 600

ANALYSIS_POLL_INTERVAL = 1
