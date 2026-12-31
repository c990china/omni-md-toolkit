# -*- coding: utf-8 -*-
"""统一配置文件（``.omni.toml``）：读取、校验、环境变量覆盖与生效配置。

纯标准库实现：Python 3.11+ 使用 ``tomllib``；3.10 若未安装 ``tomli``，
退回到覆盖本工具配置子集的极简解析器（节、字符串、整数、布尔值）。

生效顺序（低 → 高）：内置默认值 → 配置文件 → 环境变量。
"""
import json
import os
from pathlib import Path

CONFIG_FILENAME = ".omni.toml"

DEFAULTS = {
    "defaults": {
        "out_dir": "",
        "lang": "zh",
        "jobs": 1,
        "verbose": False,
    },
    "paths": {},
    "lint": {
        "fail_on": "error",
    },
}

KNOWN_KEYS = {
    "defaults": ("out_dir", "lang", "jobs", "verbose"),
    "lint": ("fail_on",),
}

FAIL_ON_CHOICES = ("error", "warning", "none")

ENV_OVERRIDES = {
    "OMNI_OUT_DIR": ("defaults", "out_dir"),
    "OMNI_LANG": ("defaults", "lang"),
    "OMNI_JOBS": ("defaults", "jobs"),
    "OMNI_VERBOSE": ("defaults", "verbose"),
    "OMNI_LINT_FAIL_ON": ("lint", "fail_on"),
}


class ConfigError(Exception):
    """配置文件语法错误或显式指定的配置文件不存在。"""


def _toml_loads():
    """返回可用的 TOML 解析函数；均不可用时返回 None（走极简回退解析器）。"""
    try:
        import tomllib
        return tomllib.loads
    except ImportError:
        pass
    try:
        import tomli
        return tomli.loads
    except ImportError:
        return None


def _parse_mini_toml(text):
    """极简 TOML 子集解析：``[section]`` 与 ``key = value``（字符串/整数/布尔）。"""
    data = {}
    section = None
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            name = line[1:-1].strip()
            if not name or name.startswith("["):
                raise ConfigError(
                    "TOML 语法错误（第 %d 行）：无法解析节头 %r；"
                    "需要 tomli 或 python3.11+" % (lineno, line))
            section = name
            data.setdefault(section, {})
            continue
        if "=" not in line:
            raise ConfigError(
                "TOML 语法错误（第 %d 行）：%r；需要 tomli 或 python3.11+" % (lineno, line))
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if not key:
            raise ConfigError(
                "TOML 语法错误（第 %d 行）：缺少键名；需要 tomli 或 python3.11+" % lineno)
        value = _parse_mini_value(value, lineno)
        if section is None:
            data[key] = value
        else:
            data.setdefault(section, {})[key] = value
    return data


def _parse_mini_value(value, lineno):
    if value[:1] == '"' and value.endswith('"') and len(value) >= 2:
        try:
            return json.loads(value)
        except ValueError as exc:
            raise ConfigError(
                "TOML 语法错误（第 %d 行）：%s；需要 tomli 或 python3.11+" % (lineno, exc))
    if value[:1] == "'" and value.endswith("'") and len(value) >= 2:
        return value[1:-1]
    lowered = value.lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    try:
        return int(value, 0)
    except ValueError:
        pass
    raise ConfigError(
        "TOML 语法错误（第 %d 行）：不支持的值 %r；需要 tomli 或 python3.11+"
        "（或只使用字符串/整数/布尔）" % (lineno, value))


def parse_toml(text):
    """解析 TOML 文本；语法错误抛 ``ConfigError``。"""
    loader = _toml_loads()
    if loader is None:
        return _parse_mini_toml(text)
    try:
        data = loader(text)
    except Exception as exc:
        raise ConfigError("TOML 语法错误：%s" % exc) from exc
    if not isinstance(data, dict):
        raise ConfigError("TOML 语法错误：顶层必须是表")
    return data


def find_config(start=None):
    """从 ``start``（默认当前目录）向上查找最近的 ``.omni.toml``；找不到返回 None。"""
    base = Path(start).resolve() if start is not None else Path.cwd().resolve()
    for parent in (base, *base.parents):
        cand = parent / CONFIG_FILENAME
        if cand.is_file():
            return cand
    return None


def _validate_raw(raw):
    """校验表结构与键名，返回 (warnings, errors)。"""
    warnings = []
    errors = []
    if not isinstance(raw, dict):
        return warnings, ["TOML 顶层必须是表"]
    for section, value in raw.items():
        if section not in DEFAULTS:
            warnings.append("未知节 [%s]" % section)
            continue
        if not isinstance(value, dict):
            errors.append("[%s] 必须是表" % section)
            continue
        if section == "paths":
            for key, val in value.items():
                if not isinstance(val, str):
                    errors.append("paths.%s 必须是字符串" % key)
            continue
        known = KNOWN_KEYS[section]
        for key, val in value.items():
            if key not in known:
                warnings.append("未知键 %s.%s" % (section, key))
                continue
            msg = _validate_value(section, key, val)
            if msg:
                errors.append(msg)
    return warnings, errors


def _validate_value(section, key, val):
    if section == "defaults":
        if key == "out_dir" and not isinstance(val, str):
            return "defaults.out_dir 必须是字符串"
        if key == "lang" and not isinstance(val, str):
            return "defaults.lang 必须是字符串"
        if key == "verbose" and not isinstance(val, bool):
            return "defaults.verbose 必须是布尔值"
        if key == "jobs":
            if isinstance(val, bool) or not isinstance(val, int) or val < 1:
                return "defaults.jobs 必须是正整数"
    if section == "lint" and key == "fail_on":
        if val not in FAIL_ON_CHOICES:
            return "lint.fail_on 必须是 %s 之一" % " / ".join(FAIL_ON_CHOICES)
    return None


def _parse_env(env):
    """把支持的环境变量解析成嵌套覆盖字典；非法值记录为 warnings。"""
    overrides = {"defaults": {}, "lint": {}}
    warnings = []
    for name, (section, key) in ENV_OVERRIDES.items():
        if name not in env:
            continue
        raw = env[name]
        if key == "jobs":
            try:
                parsed = int(raw)
            except ValueError:
                warnings.append("环境变量 %s 不是整数，已忽略：%r" % (name, raw))
                continue
            if parsed < 1:
                warnings.append("环境变量 %s 必须为正整数，已忽略：%r" % (name, raw))
                continue
            overrides[section][key] = parsed
        elif key == "verbose":
            low = raw.strip().lower()
            if low in ("1", "true", "yes", "on"):
                overrides[section][key] = True
            elif low in ("0", "false", "no", "off", ""):
                overrides[section][key] = False
            else:
                warnings.append("环境变量 %s 不是布尔值，已忽略：%r" % (name, raw))
        elif key == "fail_on":
            if raw not in FAIL_ON_CHOICES:
                warnings.append(
                    "环境变量 %s 必须是 %s 之一，已忽略：%r"
                    % (name, " / ".join(FAIL_ON_CHOICES), raw))
                continue
            overrides[section][key] = raw
        else:
            overrides[section][key] = raw
    return {k: v for k, v in overrides.items() if v}, warnings


class Config:
    """生效配置，保留来源信息供 ``config show`` 展示。"""

    def __init__(self, config_file, file_data, env_data, effective, warnings, errors):
        self.config_file = config_file
        self.file_data = file_data
        self.env_data = env_data
        self.effective = effective
        self.warnings = warnings
        self.errors = errors

    @property
    def project_dir(self):
        if self.config_file:
            return Path(self.config_file).resolve().parent
        return Path.cwd()

    def to_dict(self):
        return {
            "config_file": str(self.config_file) if self.config_file else None,
            "precedence": ["defaults", "file", "env"],
            "defaults": DEFAULTS,
            "file": self.file_data,
            "env": self.env_data,
            "effective": self.effective,
            "warnings": self.warnings,
            "errors": self.errors,
        }


def load_config(path=None, env=None, cwd=None):
    """加载生效配置。

    * ``path`` 显式指定配置文件，不存在时报错；
    * ``path`` 为 None 时从 ``cwd``（默认当前目录）向上查找 ``.omni.toml``，找不到则只用默认值 + 环境变量。
    """
    env = os.environ if env is None else env
    config_file = None
    if path is not None:
        p = Path(path)
        if not p.is_file():
            raise ConfigError("配置文件不存在：%s" % path)
        config_file = p.resolve()
    else:
        config_file = find_config(cwd)

    raw = {}
    if config_file is not None:
        try:
            text = config_file.read_text(encoding="utf-8-sig")
        except OSError as exc:
            raise ConfigError("无法读取配置文件 %s：%s" % (config_file, exc)) from exc
        if text.strip():
            raw = parse_toml(text)

    warnings, errors = _validate_raw(raw)
    env_data, env_warnings = _parse_env(env)
    warnings.extend(env_warnings)

    file_data = {}
    for section in ("defaults", "paths", "lint"):
        value = raw.get(section) if isinstance(raw, dict) else None
        if isinstance(value, dict):
            file_data[section] = value

    effective = {
        "defaults": dict(DEFAULTS["defaults"]),
        "paths": {},
        "lint": dict(DEFAULTS["lint"]),
    }
    if not errors:
        for section in ("defaults", "paths", "lint"):
            value = file_data.get(section)
            if isinstance(value, dict):
                for key, val in value.items():
                    if section == "paths" or key in KNOWN_KEYS.get(section, ()):
                        effective[section][key] = val
    for section, values in env_data.items():
        effective[section].update(values)

    return Config(config_file, file_data, env_data, effective, warnings, errors)
