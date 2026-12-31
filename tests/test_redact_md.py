# -*- coding: utf-8 -*-
"""scripts/redact_md.py（入库前脱敏）的离线测试。"""
import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
REDACT_SCRIPT = REPO_ROOT / "scripts" / "redact_md.py"

AWS_KEY = "AKIAIOSFODNN7EXAMPLE"
GITHUB_TOKEN = "ghp_" + "a1B2c3D4e5" * 4
OPENAI_KEY = "sk-proj-" + "AbCdEfGhIjKlMnOpQrStUvWx"
BEARER = "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig"
VALID_CN_ID = "11010519491231002X"
INVALID_CN_ID = "110105194912310021"
VALID_CARD = "4111111111111111"
INVALID_CARD = "4111111111111112"
PHONE = "13800138000"
EMAIL = "alice@example.com"


def _run(*args):
    return subprocess.run(
        [sys.executable, str(REDACT_SCRIPT), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def _load_redact():
    import importlib.util

    spec = importlib.util.spec_from_file_location("omdt_test_redact_md", REDACT_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------- 密钥检测

def test_secret_kinds_are_detected_and_fully_masked():
    redact = _load_redact()
    text = (
        f"AWS: {AWS_KEY}\n"
        f"GitHub: {GITHUB_TOKEN}\n"
        f"OpenAI: {OPENAI_KEY}\n"
        f"{BEARER}\n"
        "password=supersecret\n"
        "api_key=\"abc123\"\n"
    )
    out, hits = redact.redact_markdown(text)
    kinds = [h["kind"] for h in hits]
    assert kinds == [
        "aws_key", "github_token", "openai_key", "bearer_token", "credential", "credential",
    ]
    assert "[REDACTED:AWS_KEY]" in out
    assert "[REDACTED:GITHUB_TOKEN]" in out
    assert "[REDACTED:OPENAI_KEY]" in out
    assert "[REDACTED:BEARER_TOKEN]" in out
    assert out.count("[REDACTED:CREDENTIAL]") == 2
    for raw in (AWS_KEY, GITHUB_TOKEN, OPENAI_KEY, "supersecret", "abc123"):
        assert raw not in out
    assert hits[0]["line"] == 1 and hits[0]["col"] == 6


def test_private_key_block_is_detected_across_lines():
    redact = _load_redact()
    text = (
        "before\n"
        "-----BEGIN RSA PRIVATE KEY-----\n"
        "MIIEowIBAAKCAQEA\n"
        "abcdEFGH1234\n"
        "-----END RSA PRIVATE KEY-----\n"
        "after\n"
    )
    out, hits = redact.redact_markdown(text)
    assert len(hits) == 1
    assert hits[0]["kind"] == "private_key"
    assert hits[0]["line"] == 2 and hits[0]["col"] == 1
    assert "[REDACTED:PRIVATE_KEY]" in out
    assert "MIIEowIBAAKCAQEA" not in out
    assert "before" in out and "after" in out


def test_plain_words_and_short_tokens_are_not_secrets():
    redact = _load_redact()
    text = "password is a normal word\nsk-short\nAKIA123\nghp_short\n"
    out, hits = redact.redact_markdown(text)
    assert hits == []
    assert out == text


# ---------------------------------------------------------------- 个人信息

def test_email_and_region_gated_phone():
    redact = _load_redact()
    text = f"contact {EMAIL} or {PHONE}\n"
    out_default, hits_default = redact.redact_markdown(text)
    assert [h["kind"] for h in hits_default] == ["email"]
    assert "[REDACTED:EMAIL]" in out_default
    assert PHONE in out_default

    out_cn, hits_cn = redact.redact_markdown(text, region="cn")
    assert [h["kind"] for h in hits_cn] == ["email", "cn_phone"]
    assert "[REDACTED:CN_PHONE]" in out_cn
    assert PHONE not in out_cn


def test_cn_id_requires_valid_checksum():
    redact = _load_redact()
    out_valid, hits_valid = redact.redact_markdown(f"id={VALID_CN_ID}\n")
    assert [h["kind"] for h in hits_valid] == ["cn_id"]
    assert "[REDACTED:CN_ID]" in out_valid

    out_invalid, hits_invalid = redact.redact_markdown(f"id={INVALID_CN_ID}\n")
    assert hits_invalid == []
    assert INVALID_CN_ID in out_invalid


def test_bank_card_requires_luhn_and_ignores_plain_numbers():
    redact = _load_redact()
    text = (
        f"valid {VALID_CARD}\n"
        f"spaced 4111 1111 1111 1111\n"
        f"invalid {INVALID_CARD}\n"
        "order 12345678\n"
        "year 2026\n"
    )
    out, hits = redact.redact_markdown(text)
    assert [h["kind"] for h in hits] == ["bank_card", "bank_card"]
    assert "[REDACTED:BANK_CARD]" in out
    assert INVALID_CARD in out
    assert "12345678" in out and "2026" in out


# ---------------------------------------------------------------- 掩码方式与幂等

def test_partial_mask_keeps_edges_and_breaks_patterns():
    redact = _load_redact()
    text = f"{AWS_KEY} {EMAIL}\n"
    out, hits = redact.redact_markdown(text, mask="partial")
    assert hits[0]["masked"] == "AKIA***MPLE"
    assert hits[1]["masked"] == "alic***.com"
    assert "AKIA***MPLE" in out and "alic***.com" in out

    out2, hits2 = redact.redact_markdown(out, mask="partial")
    assert hits2 == []
    assert out2 == out


def test_full_mask_is_idempotent():
    redact = _load_redact()
    text = f"AWS {AWS_KEY}\nmail {EMAIL}\n{VALID_CARD}\n"
    out, hits = redact.redact_markdown(text)
    assert len(hits) == 3
    out2, hits2 = redact.redact_markdown(out)
    assert hits2 == []
    assert out2 == out


# ---------------------------------------------------------------- CLI：预览 / apply / json

def test_default_is_preview_and_does_not_write(tmp_path):
    md = tmp_path / "a.md"
    original = f"mail {EMAIL}\n"
    md.write_text(original, encoding="utf-8")
    proc = _run(str(md))
    assert proc.returncode == 0
    assert "email" in proc.stdout
    assert "共命中 1 处" in proc.stdout
    assert md.read_text(encoding="utf-8") == original
    assert not (tmp_path / "a.md.bak").exists()


def test_apply_writes_and_backup_keeps_original(tmp_path):
    md = tmp_path / "a.md"
    original = f"AWS {AWS_KEY}\nmail {EMAIL}\n"
    md.write_text(original, encoding="utf-8")
    proc = _run(str(md), "--apply", "--backup")
    assert proc.returncode == 0, proc.stderr
    assert (tmp_path / "a.md.bak").read_text(encoding="utf-8") == original
    content = md.read_text(encoding="utf-8")
    assert AWS_KEY not in content and EMAIL not in content
    assert "[REDACTED:AWS_KEY]" in content and "[REDACTED:EMAIL]" in content

    again = _run(str(md), "--apply", "--json")
    assert again.returncode == 0
    report = json.loads(again.stdout)
    assert report["total"] == 0
    assert md.read_text(encoding="utf-8") == content


def test_json_report_structure(tmp_path):
    md = tmp_path / "a.md"
    md.write_text(f"line1\nmail {EMAIL}\n", encoding="utf-8")
    proc = _run(str(md), "--json")
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert report["file"] == str(md)
    assert report["total"] == 1
    assert len(report["hits"]) == 1
    hit = report["hits"][0]
    assert set(hit) == {"kind", "line", "col", "masked"}
    assert hit["kind"] == "email"
    assert hit["line"] == 2
    assert hit["col"] == 6
    assert hit["masked"] == "[REDACTED:EMAIL]"


# ---------------------------------------------------------------- 边界

def test_empty_file_is_clean(tmp_path):
    md = tmp_path / "empty.md"
    md.write_text("", encoding="utf-8")
    proc = _run(str(md), "--json")
    assert proc.returncode == 0
    assert json.loads(proc.stdout)["total"] == 0
    assert md.read_text(encoding="utf-8") == ""


def test_code_block_still_detected(tmp_path):
    md = tmp_path / "code.md"
    md.write_text(f"```bash\nexport KEY={AWS_KEY}\n```\n", encoding="utf-8")
    proc = _run(str(md), "--apply", "--json")
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert any(h["kind"] == "aws_key" for h in report["hits"])
    assert AWS_KEY not in md.read_text(encoding="utf-8")


def test_invalid_utf8_clean_error(tmp_path):
    bad = tmp_path / "bad.md"
    payload = b"\xff\xfe\x00broken"
    bad.write_bytes(payload)
    proc = _run(str(bad), "--apply")
    assert proc.returncode == 1
    assert "Traceback" not in proc.stderr
    assert "UTF-8" in proc.stderr or "错误" in proc.stderr
    assert bad.read_bytes() == payload


def test_missing_file_clean_error(tmp_path):
    proc = _run(str(tmp_path / "missing.md"))
    assert proc.returncode == 1
    assert "Traceback" not in proc.stderr


def test_large_file_streams_and_redacts(tmp_path):
    md = tmp_path / "big.md"
    lines = ["普通正文行，没有敏感信息。" for _ in range(20000)]
    lines.append(f"末尾泄露 {AWS_KEY}")
    md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    proc = _run(str(md), "--apply", "--json")
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert report["total"] == 1
    assert report["hits"][0]["line"] == 20001
    text = md.read_text(encoding="utf-8")
    assert AWS_KEY not in text
    assert "[REDACTED:AWS_KEY]" in text


def test_cli_subcommand_redact_points_to_script(tmp_path):
    md = tmp_path / "a.md"
    md.write_text(f"mail {EMAIL}\n", encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "omni_md_toolkit", "redact", str(md), "--json"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["total"] == 1


def test_apply_preserves_file_mode(tmp_path):
    """回归 #35：--apply 写回不得把 0640 放宽为 0644（临时文件继承原权限）。"""
    import os as _os
    import stat as _stat

    md = tmp_path / "secret.md"
    md.write_text("联系 alice@example.com\n", encoding="utf-8")
    _os.chmod(md, 0o640)
    proc = _run(str(md), "--apply")
    assert proc.returncode == 0, proc.stderr
    assert _stat.S_IMODE(_os.stat(md).st_mode) == 0o640
