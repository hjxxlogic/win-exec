#!/usr/bin/env python3
from __future__ import annotations

import argparse
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


MODULE_PATH = Path(__file__).with_name("win_exec.py")
SPEC = importlib.util.spec_from_file_location("win_exec", MODULE_PATH)
assert SPEC and SPEC.loader
win_exec = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = win_exec
SPEC.loader.exec_module(win_exec)


class WinExecTests(unittest.TestCase):
    def test_parse_env_assignments(self) -> None:
        parsed = win_exec.parse_env_assignments(["A=1", "B=", "NAME=value=tail"])
        self.assertEqual(parsed, {"A": "1", "B": "", "NAME": "value=tail"})

    def test_parse_env_assignments_rejects_invalid(self) -> None:
        with self.assertRaises(win_exec.WinExecError):
            win_exec.parse_env_assignments(["MISSING"])

    def test_decode_windows_text_falls_back_to_non_utf8_codepages(self) -> None:
        self.assertEqual(win_exec.decode_windows_text("中文".encode("gb18030")), "中文")

    def test_normalize_argv_paths_converts_existing_local_paths(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            cwd = Path(temp_dir)
            source = cwd / "project" / "demo.sln"
            source.parent.mkdir()
            source.write_text("placeholder", encoding="utf-8")

            with mock.patch.object(
                win_exec,
                "wsl_to_windows_path",
                side_effect=lambda value: f"WIN::{Path(value)}",
            ):
                normalized = win_exec.normalize_argv_paths(
                    ["./project/demo.sln", ".\\project\\demo.sln", "/nologo", "plain-token"],
                    cwd,
                )

        self.assertEqual(
            normalized,
            [f"WIN::{source.resolve()}", f"WIN::{source.resolve()}", "/nologo", "plain-token"],
        )

    def test_normalize_argv_paths_converts_embedded_option_path_values(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            cwd = Path(temp_dir)
            source_dir = cwd / "project"
            source_dir.mkdir()
            module_path = source_dir / "module.py"
            module_path.write_text("print('placeholder')\n", encoding="utf-8")

            with mock.patch.object(
                win_exec,
                "wsl_to_windows_path",
                side_effect=lambda value: f"WIN::{Path(value)}",
            ):
                normalized = win_exec.normalize_argv_paths(
                    [
                        f"-DROOT:PATH={source_dir}",
                        "--module=.\\project\\module.py",
                        "/p:OutDir=./project",
                        "--keep=E:/already/windows",
                        "NAME=./project/module.py",
                    ],
                    cwd,
                )

        self.assertEqual(
            normalized,
            [
                f"-DROOT:PATH=WIN::{source_dir.resolve()}",
                f"--module=WIN::{module_path.resolve()}",
                f"/p:OutDir=WIN::{source_dir.resolve()}",
                "--keep=E:/already/windows",
                "NAME=./project/module.py",
            ],
        )

    def test_build_request_for_shell_command(self) -> None:
        args = argparse.Namespace(
            cwd="/tmp",
            env=["A=1"],
            vs_dev=True,
            vs_devcmd=None,
            vswhere=None,
            shell="powershell",
            command_string="Get-Location",
            command_argv=[],
            skip_arg_path_normalization=False,
        )
        with mock.patch.object(win_exec, "wsl_to_windows_path", side_effect=lambda value: f"WIN::{value}"):
            request = win_exec.build_request(args)

        self.assertEqual(request["cwd_windows"], "WIN::/tmp")
        self.assertEqual(request["command"], "Get-Location")
        self.assertTrue(request["vs_dev"])
        self.assertEqual(request["env"], {"A": "1"})


if __name__ == "__main__":
    unittest.main()
