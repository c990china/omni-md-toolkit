# -*- coding: utf-8 -*-
"""omni-md-toolkit Shell 补全脚本生成器。

用法：
  python scripts/completion.py bash
  python scripts/completion.py zsh
  python scripts/completion.py powershell

纯生成文本，无任何副作用；枚举 cli.py 中注册的全部子命令名。
"""
import argparse
import ast
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

FALLBACK_COMMANDS = [
    "convert", "pipeline", "md_reorganizer", "md_lint", "fix_tables",
    "ad_clean", "docx_merge_table", "docx_pptx_to_md", "doc_to_docx",
    "extract_text_pdf", "kindle_to_md", "ocr_llm", "media_extract",
    "llm_review", "doctor", "completion",
]


def _candidate_cli_files():
    here = Path(__file__).resolve()
    parent = here.parent
    return [
        parent.parent / "cli.py",                                # pip 安装布局：包内 scripts/
        parent.parent / "src" / "omni_md_toolkit" / "cli.py",    # 源码仓库布局
    ]


def _commands_from_cli_file(path: Path):
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "COMMANDS":
                    try:
                        value = ast.literal_eval(node.value)
                    except Exception:
                        return None
                    if isinstance(value, dict):
                        return [str(k) for k in value]
    return None


def get_command_names():
    for cand in _candidate_cli_files():
        if cand.is_file():
            names = _commands_from_cli_file(cand)
            if names:
                return names
    return list(FALLBACK_COMMANDS)


def render_bash(commands):
    words = " ".join(commands + ["list"])
    return f"""# omni-md-toolkit bash completion
_omni_md_toolkit_completions() {{
  local cur="${{COMP_WORDS[COMP_CWORD]}}"
  if [[ $COMP_CWORD -eq 1 ]]; then
    COMPREPLY=( $(compgen -W "{words}" -- "$cur") )
  fi
}}
complete -F _omni_md_toolkit_completions omni-md-toolkit omdt
"""


def render_zsh(commands):
    words = " ".join(commands + ["list"])
    return f"""#compdef omni-md-toolkit omdt
# omni-md-toolkit zsh completion
_omni_md_toolkit() {{
  local -a commands
  commands=({words})
  _describe 'command' commands
}}
compdef _omni_md_toolkit omni-md-toolkit omdt
"""


def render_powershell(commands):
    words = "','".join(commands + ["list"])
    return f"""# omni-md-toolkit PowerShell completion
Register-ArgumentCompleter -Native -CommandName omni-md-toolkit,omdt -ScriptBlock {{
  param($wordToComplete, $commandAst, $cursorPosition)
  $commands = @('{words}')
  $commands | Where-Object {{ $_ -like "$wordToComplete*" }} | ForEach-Object {{
    [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
  }}
}}
"""


def main(argv=None):
    ap = argparse.ArgumentParser(description="生成 omni-md-toolkit 的 Shell 补全脚本")
    ap.add_argument("shell", choices=["bash", "zsh", "powershell"],
                    help="目标 shell")
    args = ap.parse_args(argv)

    commands = get_command_names()
    if args.shell == "bash":
        text = render_bash(commands)
    elif args.shell == "zsh":
        text = render_zsh(commands)
    else:
        text = render_powershell(commands)
    sys.stdout.write(text)
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
