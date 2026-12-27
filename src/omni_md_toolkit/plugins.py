# -*- coding: utf-8 -*-
"""第三方插件发现与加载（Python entry points）。

插件在自身 ``pyproject.toml`` 中注册::

    [project.entry-points."omni_md_toolkit.commands"]
    wordcount = "my_pkg.wordcount:main"

入口函数签名为 ``main(argv: list[str]) -> int``，与原生命令脚本的参数/退出码约定一致。
插件发现与导入失败（重名、导入报错、非 callable）一律记录为 error 项，不抛异常。
"""
import importlib.metadata

ENTRY_POINT_GROUP = "omni_md_toolkit.commands"


def _dist_name(ep):
    dist = getattr(ep, "dist", None)
    if dist is None:
        return None
    return getattr(dist, "name", None) or str(dist)


def _resolve_entry_point(ep):
    """把单个 EntryPoint 变成 (name, module, dist)；缺字段时降级为空值。"""
    name = getattr(ep, "name", "") or ""
    module = getattr(ep, "value", None)
    if module is None:
        module = getattr(ep, "module", "") or ""
    return name, module, _dist_name(ep)


def _iter_entry_points():
    eps = importlib.metadata.entry_points(group=ENTRY_POINT_GROUP)
    return list(eps)


def list_plugins():
    """发现全部插件，返回 ``[{name, module, dist, error}]``（按 name 排序）。

    发现阶段的失败不抛出：重名、导入异常、入口不是 callable 都作为带 ``error`` 的项返回，
    正常项的 ``error`` 为 ``None``。
    """
    try:
        eps = _iter_entry_points()
    except Exception as exc:  # noqa: BLE001 - 发现失败也不能让 CLI 崩掉
        return [{"name": "<discovery>", "module": None, "dist": None,
                 "error": f"{type(exc).__name__}: {exc}"}]

    items = []
    seen = set()
    for ep in eps:
        name, module, dist = _resolve_entry_point(ep)
        if not name:
            items.append({"name": "", "module": module, "dist": dist,
                          "error": "插件缺少名称"})
            continue
        if name in seen:
            items.append({"name": name, "module": module, "dist": dist,
                          "error": f"插件名重复：{name}"})
            continue
        seen.add(name)
        try:
            fn = ep.load()
        except Exception as exc:  # noqa: BLE001 - 单个插件导入失败不影响其它插件
            items.append({"name": name, "module": module, "dist": dist,
                          "error": f"{type(exc).__name__}: {exc}"})
            continue
        if not callable(fn):
            items.append({"name": name, "module": module, "dist": dist,
                          "error": "入口对象不可调用"})
            continue
        items.append({"name": name, "module": module, "dist": dist, "error": None})
    items.sort(key=lambda item: (item.get("name") or "", item.get("module") or ""))
    return items


def load_plugin(name):
    """按名称加载插件入口并返回 callable；失败时抛出带中文说明的 ``ValueError``。"""
    try:
        eps = _iter_entry_points()
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"插件发现失败：{type(exc).__name__}: {exc}") from exc

    matches = [ep for ep in eps if (getattr(ep, "name", "") or "") == name]
    if not matches:
        raise ValueError(f"未找到插件：{name}")
    if len(matches) > 1:
        raise ValueError(f"插件名重复：{name}")

    ep = matches[0]
    try:
        fn = ep.load()
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"插件 {name} 导入失败：{type(exc).__name__}: {exc}") from exc
    if not callable(fn):
        raise ValueError(f"插件 {name} 的入口对象不可调用")
    return fn
