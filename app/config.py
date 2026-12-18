"""魔方幻影 · 全局配置。

所有路径与运行参数均可通过环境变量覆盖，便于本地开发与后续部署。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
APP_DIR = BASE_DIR / "app"
TEMPLATES_DIR = APP_DIR / "templates"
STATIC_DIR = APP_DIR / "static"

DATA_DIR = Path(os.getenv("PHANTOM_DATA_DIR", str(BASE_DIR / "data")))
ONTOLOGY_DIR = Path(os.getenv("PHANTOM_ONTOLOGY_DIR", str(DATA_DIR / "ontology")))
MATERIALIZED_DIR = Path(os.getenv("PHANTOM_MATERIALIZED_DIR", str(DATA_DIR / "materialized")))
SAMPLE_DIR = Path(os.getenv("PHANTOM_SAMPLE_DIR", str(DATA_DIR / "samples")))
DB_PATH = Path(os.getenv("PHANTOM_DB_PATH", str(DATA_DIR / "phantom.db")))
DEMO_DB_PATH = Path(os.getenv("PHANTOM_DEMO_DB", str(DATA_DIR / "demo_ops.db")))
BANK_DB_PATH = Path(os.getenv("PHANTOM_BANK_DB", str(DATA_DIR / "bank_scitech.db")))

DEFAULT_ONTOLOGY_ID = "power-ops"


def _flag(name: str, default: str = "1") -> bool:
    return (os.getenv(name, default) or "").strip().lower() in {"1", "true", "yes", "on"}


def _csv(name: str, default: str) -> tuple[str, ...]:
    raw = os.getenv(name, default)
    return tuple(item.strip() for item in raw.split(",") if item.strip())


@dataclass(frozen=True)
class Brand:
    name: str = "魔方幻影"
    english: str = "MAGIC CUBE PHANTOM"
    subtitle: str = "社会世界模型智能体平台"
    english_subtitle: str = "SOCIAL WORLD MODEL · AGENT"
    slogan: str = "以社会世界模型，扩展行业智能体应用"
    version: str = "0.1.0"
    company: str = "魔方幻影实验室"


@dataclass(frozen=True)
class Settings:
    brand: Brand = field(default_factory=Brand)
    host: str = os.getenv("PHANTOM_HOST", "127.0.0.1")
    port: int = int(os.getenv("PHANTOM_PORT", "8010"))
    debug: bool = _flag("PHANTOM_DEBUG", "1")
    auto_seed: bool = _flag("PHANTOM_AUTO_SEED", "1")
    db_path: Path = DB_PATH
    demo_db_path: Path = DEMO_DB_PATH
    bank_db_path: Path = BANK_DB_PATH
    ontology_dir: Path = ONTOLOGY_DIR
    materialized_dir: Path = MATERIALIZED_DIR
    sample_dir: Path = SAMPLE_DIR
    cors_origins: tuple[str, ...] = _csv(
        "PHANTOM_CORS_ORIGINS",
        "http://127.0.0.1:8010,http://localhost:8010",
    )
    max_upload_bytes: int = int(os.getenv("PHANTOM_MAX_UPLOAD", str(12 * 1024 * 1024)))
    default_context_budget: int = int(os.getenv("PHANTOM_CONTEXT_BUDGET", "6000"))
    max_tool_rows: int = int(os.getenv("PHANTOM_MAX_TOOL_ROWS", "80"))

    @property
    def database_url(self) -> str:
        return f"sqlite:///{self.db_path}"


settings = Settings()
BRAND = settings.brand

SITE = {
    "name": BRAND.name,
    "english": BRAND.english,
    "subtitle": BRAND.subtitle,
    "english_subtitle": BRAND.english_subtitle,
    "slogan": BRAND.slogan,
    "version": BRAND.version,
    "company": BRAND.company,
}

# LLM 预设：全部走 OpenAI 兼容协议，便于统一接入。
LLM_PRESETS: dict[str, dict[str, str]] = {
    "deepseek": {
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "note": "推理与工具调用均衡，适合本体分析。",
    },
    "dashscope": {
        "label": "通义千问 · DashScope",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-plus",
        "note": "中文语义与长上下文表现稳定。",
    },
    "moonshot": {
        "label": "Moonshot",
        "base_url": "https://api.moonshot.cn/v1",
        "model": "moonshot-v1-8k",
        "note": "国内网络可达。",
    },
    "zhipu": {
        "label": "智谱 GLM",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "model": "glm-4-flash",
        "note": "轻量快速。",
    },
    "openai": {
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "note": "需要国际网络。",
    },
    "ollama": {
        "label": "Ollama · 本地",
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "qwen2.5:7b",
        "note": "完全离线，需本地已启动 Ollama。",
    },
    "custom": {
        "label": "自定义 · OpenAI 兼容",
        "base_url": "",
        "model": "",
        "note": "任意兼容 /chat/completions 的服务。",
    },
}
