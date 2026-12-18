"""Offline diagnostics, reporting, privacy, and eval regressions."""
import json
import os
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import REPO_ROOT, load_script, run_script

pytestmark = pytest.mark.unit


def test_extra_tools_used_for_version_and_device(tmp_path, monkeypatch):
    doctor = load_script("doctor.py")
    for variable in ("APKREV_NO_DEVICE", "ANDROID_HOME", "ANDROID_SDK_ROOT", "JAVA_HOME"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.setenv("APKREV_TOOLS", str(tmp_path))
    adb = tmp_path / ("adb.exe" if os.name == "nt" else "adb")
    adb.touch(mode=0o755)
    probe = doctor.caps.Probe()
    monkeypatch.setattr(doctor, "_PROBE", probe)
    calls = []

    def fake(cmd, timeout=15):
        calls.append(cmd)
        if "devices" in cmd:
            return 0, "* daemon started successfully *\nList of devices attached\nA offline\nB device model:test\nC unauthorized"
        return 0, "sample version"

    monkeypatch.setattr(doctor, "run", fake)
    monkeypatch.setattr(doctor.caps, "_run", fake)
    assert doctor.tool_info()["adb"]["version"] == "sample version"
    assert doctor.device_report()["target"] == "B"
    assert probe.device()["devices"] == ["B"]
    assert any(c[1:] == ["version"] for c in calls)
    adb_calls = [c for c in calls if c[1] in ("version", "devices", "-s")]
    assert all(Path(c[0]) == adb for c in adb_calls)
    assert any(c[1] == "-s" and c[2] == "B" for c in adb_calls)
    assert not doctor.device_report("C")["available"]
    assert not doctor.device_report("A")["devices"]
    assert not doctor.device_report("absent")["available"]


@pytest.mark.parametrize("listing", ["A offline", "A unauthorized", "A recovery", ""])
def test_no_ready_devices(monkeypatch, listing):
    doctor = load_script("doctor.py")
    monkeypatch.setattr(doctor, "which", lambda name: "adb")

    def fake(cmd, timeout):
        assert cmd == ["adb", "devices", "-l"]
        return 0, "List of devices attached\n" + listing

    monkeypatch.setattr(doctor, "run", fake)
    assert not doctor.device_report()["available"]


def test_version_and_build_tools_warnings():
    doctor = load_script("doctor.py")
    tools = {"java": {"version": 'openjdk version "17.0.1"'},
             "javac": {"version": "javac 21.1"},
             "zipalign": {"path": "a/zipalign"}, "apksigner": {"path": "b/apksigner"}}
    assert len(doctor.compatibility_warnings(tools)) == 2


def test_sdk_numeric_order(tmp_path, monkeypatch):
    cap = load_script("capabilities.py")
    monkeypatch.setenv("ANDROID_HOME", str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.delenv("APKREV_TOOLS", raising=False)
    for version in ("9.0.0", "34.0.0"):
        tool = tmp_path / "build-tools" / version / ("aapt.exe" if os.name == "nt" else "aapt")
        tool.parent.mkdir(parents=True)
        tool.touch(mode=0o755)
    assert Path(cap.Probe().which("aapt")) == tool


def make_apk(path, permission, lib):
    manifest = (f'<manifest xmlns:android="http://schemas.android.com/apk/res/android">'
                f'<uses-permission android:name="{permission}"/></manifest>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("AndroidManifest.xml", manifest)
        z.writestr("lib/arm64-v8a/libsample.so", lib)
        z.writestr(f"assets/{permission}/<script>/token=xyz", b"")
    return path


@pytest.mark.parametrize("fmt", ["json", "html", "markdown"])
def test_reports_and_overwrite_guard(tmp_path, fmt):
    a = make_apk(tmp_path / "a.apk", "OLD", b"AA")
    b = make_apk(tmp_path / "b.apk", "NEW", b"BB")
    output = tmp_path / "out"
    argv = [a, b, "--format", fmt, "--output", output]
    result = run_script("apk_diff.py", argv)
    assert result.returncode == 0, result.output
    text = output.read_text(encoding="utf-8")
    assert "xyz" not in text and "[redacted]" in text
    assert "OLD" in text and "NEW" in text and "libsample.so" in text
    if fmt == "json":
        doc = json.loads(text)
        assert doc["permissions"] == {"added": ["NEW"], "removed": ["OLD"]}
        assert doc["manifest_sha256"]["before"] != doc["manifest_sha256"]["after"]
        assert doc["native_libraries"]["changed"] == ["lib/arm64-v8a/libsample.so"]
    elif fmt == "html":
        assert "<script>" not in text and "&lt;script&gt;" in text
    else:
        assert text.startswith("# APK comparison")
    assert run_script("apk_diff.py", argv).returncode == 2
    assert output.read_text(encoding="utf-8") == text


def test_binary_permissions(tmp_path, monkeypatch):
    diff = load_script("apk_diff.py")
    path = tmp_path / "sample.apk"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(diff.MANIFEST, b"\x03\x00")
    assert diff.permissions(path, SimpleNamespace(which=lambda _: None)) is None
    probe = SimpleNamespace(which=lambda _: "aapt")
    out = SimpleNamespace(returncode=0, stdout="package: sample\nuses-permission: name='CAMERA'\n")
    monkeypatch.setattr(diff.subprocess, "run", lambda *a, **kw: out)
    assert diff.permissions(path, probe) == {"CAMERA"}
    out.stdout = "package: sample\nuses-permission: unreadable\n"
    assert diff.permissions(path, probe) is None
    out.returncode = 1
    assert diff.permissions(path, probe) is None


def test_filter_log():
    text = ('Authorization: Bearer fake_value\nCookie: a=123; b=456\n'
            'token=notpublic joe@example.org 010-0000-0000 /home/' 'guest/file\n'
            '{"password": "xyz abc"}\nkeep this\n')
    result = run_script("redact.py", ["-"], stdin=text)
    assert result.returncode == 0
    for value in ("fake_value", "a=123", "b=456", "notpublic", "joe@", "010-", "guest", "xyz", "abc"):
        assert value not in result.stdout
    assert "keep this" in result.stdout


def test_eval_inventory_and_grades(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(REPO_ROOT))
    import check_evals
    assert len(check_evals.inventory()) >= 4
    for arm, verdict in zip(check_evals.ARMS, ("pass", "fail")):
        folder = tmp_path / "1" / arm
        folder.mkdir(parents=True)
        grade = folder / "grading.json"
        grade.write_text(json.dumps({"verdicts": [verdict]}))
    assert check_evals.aggregate({1: 1}, tmp_path)[0]["delta"] == 1
    grade.write_text('{"verdicts":["ungradable"]}')
    assert check_evals.aggregate({1: 1}, tmp_path)[0]["delta"] is None
    with pytest.raises(ValueError):
        check_evals.aggregate({1: 2}, tmp_path)


def test_share_summary_excludes_raw_data():
    result = run_script("doctor.py", ["--share"], timeout=60)
    data = json.loads(result.stdout)
    assert data["exit_code"] == result.returncode
    assert data["online_devices"] == 0
    assert "device" not in data and "evidence" not in data and "tools" not in data
    assert str(REPO_ROOT) not in result.stdout


@pytest.mark.parametrize("listing,serial", [("a device\nb device", []), ("a device", ["--serial", "b"])])
def test_preflight_stops_before_ambiguous_device(monkeypatch, listing, serial):
    preflight = load_script("preflight.py")
    monkeypatch.delenv("APKREV_NO_DEVICE", raising=False)
    monkeypatch.setattr(sys, "argv", ["preflight.py", "--adb", sys.executable, *serial])

    def fake(cmd, timeout=60):
        assert cmd[1:] == ["devices", "-l"]
        return 0, "List of devices attached\n" + listing

    monkeypatch.setattr(preflight, "run", fake)
    assert preflight.main() == 1
