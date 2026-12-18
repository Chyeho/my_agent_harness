"""配置加载：API Key 等敏感信息只从 .env 读取。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class ConfigError(Exception):
    """配置缺失或不合法时抛出。"""


@dataclass(frozen=True)
class Settings:
    """运行期配置，全部来自环境变量。"""

    api_key: str
    base_url: str
    model: str
    max_tool_rounds: int = 5
    token_budget: int = 6000
    max_messages: int = 40
    recent_messages: int = 12


def load_settings(env_path: Path | None = None) -> Settings:
    """读取 .env 并校验必填项；报错信息只包含变量名，不包含值。"""
    path = env_path or PROJECT_ROOT / ".env"
    if path.exists():
        load_dotenv(path, override=False)

    values = {
        "OPENAI_API_KEY": os.getenv("OPENAI_API_KEY", "").strip(),
        "OPENAI_BASE_URL": os.getenv("OPENAI_BASE_URL", "").strip(),
        "MODEL": os.getenv("MODEL", "").strip(),
    }
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise ConfigError(
            "缺少必要配置：" + "、".join(missing) + f"。请参考 {PROJECT_ROOT / '.env.example'} 创建 .env"
        )

    return Settings(
        api_key=values["OPENAI_API_KEY"],
        base_url=values["OPENAI_BASE_URL"],
        model=values["MODEL"],
    )
