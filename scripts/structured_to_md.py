# -*- coding: utf-8 -*-
"""结构化数据 (.json / .xml / .yaml) -> Markdown。

- JSON：对象 -> 键值列表 / 嵌套标题树；对象数组 -> GFM 表格（列取并集）
- XML：ElementTree 遍历 -> 嵌套标题 / 列表（含属性）
- YAML：环境有 pyyaml 则支持，否则干净报错提示 ``pip install pyyaml``（不硬依赖）

用法：

    python scripts/structured_to_md.py <in.json|xml|yaml> [-o out.md]
"""
import argparse
import json
import os
import sys
import xml.etree.ElementTree as ET

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def die(msg):
    print("错误：%s" % msg, file=sys.stderr)
    return 1


def scalar_str(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value).replace("\n", " ").strip()


def escape_cell(text):
    return scalar_str(text).replace("|", "\\|")


def is_list_of_dicts(value):
    return isinstance(value, list) and bool(value) and all(isinstance(x, dict) for x in value)


def to_table(rows):
    """rows: list[dict]，列取并集（保持首次出现顺序）。"""
    cols = []
    for row in rows:
        for k in row:
            if k not in cols:
                cols.append(k)
    if not cols:
        return []
    header = "| " + " | ".join(escape_cell(c) for c in cols) + " |"
    sep = "| " + " | ".join("---" for _ in cols) + " |"
    lines = [header, sep]
    for row in rows:
        cells = [escape_cell(row.get(c, "")) for c in cols]
        lines.append("| " + " | ".join(cells) + " |")
    return lines


def json_to_blocks(value, level=1, heading_key=None):
    """把 JSON 值转换为 markdown 块列表。level 从 1 开始（# 级别）。"""
    blocks = []
    hprefix = "#" * min(max(level, 1), 6)

    if heading_key is not None:
        blocks.append("%s %s" % (hprefix, heading_key))

    if isinstance(value, dict):
        if not value:
            blocks.append("_（空对象）_")
            return blocks
        for k, v in value.items():
            if isinstance(v, dict):
                blocks.extend(json_to_blocks(v, level + 1, str(k)))
            elif isinstance(v, list):
                if is_list_of_dicts(v):
                    blocks.append("%s %s" % ("#" * min(level + 1, 6), k))
                    blocks.extend(to_table(v))
                elif v and all(not isinstance(x, (dict, list)) for x in v):
                    blocks.append("- **%s**：" % k)
                    blocks.extend("  - %s" % scalar_str(x) for x in v)
                elif v:
                    blocks.append("%s %s" % ("#" * min(level + 1, 6), k))
                    blocks.extend(json_to_blocks(v, level + 2))
                else:
                    blocks.append("- **%s**：（空数组）" % k)
            else:
                blocks.append("- **%s**：%s" % (k, scalar_str(v)))
        return blocks

    if isinstance(value, list):
        if is_list_of_dicts(value):
            blocks.extend(to_table(value))
        elif not value:
            blocks.append("_（空数组）_")
        else:
            for item in value:
                if isinstance(item, dict):
                    blocks.extend(json_to_blocks(item, level + 1))
                elif isinstance(item, list):
                    blocks.append("- %s" % scalar_str(item))
                else:
                    blocks.append("- %s" % scalar_str(item))
        return blocks

    blocks.append(scalar_str(value))
    return blocks


def convert_json(data):
    blocks = json_to_blocks(data, level=1)
    return "\n\n".join(b for b in blocks if b is not None).strip() + "\n"


# ---------------------------------------------------------------- XML

def xml_to_blocks(elem, level=1):
    blocks = []
    tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
    hprefix = "#" * min(max(level, 1), 6)
    blocks.append("%s %s" % (hprefix, tag))
    if elem.attrib:
        for k, v in elem.attrib.items():
            k = k.split("}")[-1] if "}" in k else k
            blocks.append("- **%s**：%s" % (k, v))
    text = (elem.text or "").strip()
    if text:
        blocks.append(text)
    children = list(elem)
    if children:
        for child in children:
            child_blocks = xml_to_blocks(child, level + 1)
            blocks.extend(child_blocks)
            tail = (child.tail or "").strip()
            if tail:
                blocks.append(tail)
    return blocks


def convert_xml(text):
    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        raise ValueError("XML 解析失败：%s" % e)
    blocks = xml_to_blocks(root, level=1)
    return "\n\n".join(b for b in blocks if b is not None).strip() + "\n"


# ---------------------------------------------------------------- YAML

def convert_yaml(text):
    try:
        import yaml
    except ImportError:
        raise RuntimeError("当前环境未安装 pyyaml，无法解析 YAML；请先运行：pip install pyyaml")
    try:
        data = yaml.safe_load(text)
    except Exception as e:
        raise ValueError("YAML 解析失败：%s" % e)
    return convert_json(data)


def detect_format(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".json":
        return "json"
    if ext == ".xml":
        return "xml"
    if ext in (".yaml", ".yml"):
        return "yaml"
    return None


def convert_file(path):
    fmt = detect_format(path)
    if fmt is None:
        raise ValueError("不支持的扩展名：%s（支持 .json / .xml / .yaml / .yml）" % os.path.splitext(path)[1])
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            text = f.read()
    except OSError as e:
        raise ValueError("无法读取文件：%s" % e)
    if fmt == "json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            raise ValueError("JSON 解析失败：%s" % e)
        return convert_json(data)
    if fmt == "xml":
        return convert_xml(text)
    return convert_yaml(text)


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="structured_to_md",
        description="结构化数据 JSON / XML / YAML -> Markdown（对象转标题树/键值，数组对象转 GFM 表格）")
    ap.add_argument("input", help="输入 .json / .xml / .yaml / .yml 文件")
    ap.add_argument("-o", "--output", default=None, help="输出 .md（默认同名同目录）")
    args = ap.parse_args(argv)

    src = args.input
    if not os.path.isfile(src):
        return die("文件不存在：%s" % src)
    out = args.output or os.path.splitext(src)[0] + ".md"

    try:
        md = convert_file(src)
    except RuntimeError as e:
        return die(str(e))
    except Exception as e:
        return die("转换失败：%s" % e)

    try:
        with open(out, "w", encoding="utf-8") as f:
            f.write(md)
    except Exception as e:
        return die("写入失败：%s" % e)
    print("已输出：%s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
