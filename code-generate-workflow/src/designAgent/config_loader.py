"""
designAgent.config_loader · YAML 配置加载
==========================================

读 src/designAgent/config/<name>.yaml → FlowConfig（schemas.py 里的 Pydantic 模型）。

约定：
  - 凭据**绝不**直接写在 YAML，统一通过 credentials.username_env / password_env 引用 .env。
  - 加载时只**校验** env 变量是否存在，不把明文塞进 FlowConfig。
  - 真正取值由调用方在需要时通过 resolve_credentials() 拿。

系统配置（system.yaml）支持 ${ENV_VAR} 语法引用环境变量，
也支持 ${ENV_VAR:-default} 带默认值的写法。
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from .schemas import FlowConfig

try:
    import yaml  # type: ignore
except ImportError as e:  # pragma: no cover
    raise RuntimeError(
        "缺少依赖 pyyaml，请安装：pip install pyyaml"
    ) from e


# ---------- ${ENV_VAR} 解析 ----------

_ENV_VAR_PATTERN = re.compile(r'\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-(.*?))?\}')


def _resolve_env_vars(obj: Any) -> Any:
    """递归解析 YAML 值中的 ${ENV_VAR} 和 ${ENV_VAR:-default} 引用。"""
    if isinstance(obj, str):
        def _replace(m: re.Match) -> str:
            var_name = m.group(1)
            default = m.group(2)  # None if no :- syntax
            val = os.getenv(var_name)
            if val is not None:
                return val
            if default is not None:
                return default
            return m.group(0)  # 保留原样，让后续校验报错
        return _ENV_VAR_PATTERN.sub(_replace, obj)
    elif isinstance(obj, dict):
        return {k: _resolve_env_vars(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [_resolve_env_vars(item) for item in obj]
    return obj


def load_system_config() -> dict[str, Any]:
    """加载 config/system.yaml 并解析 ${ENV_VAR} 引用。"""
    p = Path(__file__).parent / "config" / "system.yaml"
    if not p.exists():
        raise FileNotFoundError(f"系统配置不存在: {p}")
    raw = p.read_text(encoding="utf-8")
    data = yaml.safe_load(raw) or {}
    return _resolve_env_vars(data)


def load_config(path: str | Path) -> FlowConfig:
    """读 YAML 并校验为 FlowConfig。

    参数 path 既可以是绝对/相对路径，也可以是 'jd_login' 这种简写——
    后者会被解析为 src/designAgent/config/jd_login.yaml。
    """
    p = _resolve_config_path(path)
    if not p.exists():
        raise FileNotFoundError(f"找不到配置文件: {p}")

    raw = p.read_text(encoding="utf-8")
    try:
        data = yaml.safe_load(raw) or {}
    except yaml.YAMLError as e:
        raise RuntimeError(f"YAML 解析失败 [{p}]: {e}") from e

    if not isinstance(data, dict):
        raise RuntimeError(f"配置文件顶层必须是字典: {p}")

    data["source_path"] = str(p)

    try:
        cfg = FlowConfig.model_validate(data)
    except ValidationError as e:
        raise RuntimeError(f"配置不合法 [{p}]: {e}") from e

    _validate_env_refs(cfg)
    return cfg


def resolve_credentials(cfg: FlowConfig) -> dict[str, str]:
    """运行时从环境变量取值。返回 {'username': ..., 'password': ..., 其他}。

    缺值时该字段不出现，不会塞 None——让调用方显式判断。
    """
    out: dict[str, str] = {}
    creds = cfg.credentials
    if creds.username_env:
        v = os.getenv(creds.username_env)
        if v:
            out["username"] = v
    if creds.password_env:
        v = os.getenv(creds.password_env)
        if v:
            out["password"] = v
    for logical, env_var in creds.extra_env.items():
        v = os.getenv(env_var)
        if v:
            out[logical] = v
    return out


def describe_config(cfg: FlowConfig) -> dict:
    """脱敏后的快照——日志友好。"""
    creds_avail = list(resolve_credentials(cfg).keys())
    return {
        "flow_id": cfg.flow_id,
        "start_url": cfg.start_url,
        "goal_preview": cfg.goal[:60].replace("\n", " ") + ("..." if len(cfg.goal) > 60 else ""),
        "tools": cfg.tools,
        "credentials_available": creds_avail,
        "constraints": cfg.constraints.model_dump(),
        "source_path": str(cfg.source_path) if cfg.source_path else None,
    }


# ---------- internals ----------


def _resolve_config_path(path: str | Path) -> Path:
    p = Path(path)
    if p.is_absolute() or p.exists():
        return p

    # 简写：'jd_login' → src/designAgent/config/jd_login.yaml
    base = Path(__file__).parent / "config"
    candidate = base / p
    if candidate.exists():
        return candidate
    if not str(p).endswith((".yaml", ".yml")):
        candidate = base / f"{p}.yaml"
        if candidate.exists():
            return candidate
    return p  # 让 load_config 报"找不到"


def _validate_env_refs(cfg: FlowConfig) -> None:
    """启动时检查 env 引用是否存在；缺了就早失败，避免跑到一半才发现。"""
    creds = cfg.credentials
    missing: list[str] = []
    for env in [creds.username_env, creds.password_env, *creds.extra_env.values()]:
        if env and not os.getenv(env):
            missing.append(env)
    if missing:
        raise RuntimeError(
            f"配置引用了不存在的环境变量: {missing}（请检查 .env 是否被 load_dotenv 加载）"
        )