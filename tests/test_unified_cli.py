"""Exercise the installed layout via public commands with synthetic, offline projects."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "plc-hmi"
sys.path.insert(0, str(ROOT / "scprj"))
sys.path.insert(0, str(ROOT / "scprj/tests"))
from test_format_reader import cstring, wrapped


def make_project(path):
    suffix = path.suffix.lower()
    if suffix == ".xdp":
        with ZipFile(path, "w") as archive:
            archive.writestr("prjinfo.xmd", "<SeriableXDPProject><ProjectDesc>demo</ProjectDesc></SeriableXDPProject>")
            archive.writestr("plc1/poulist.xmd", "<SerialPOU><STPOUList><POUInfo><Name>B</Name>"
                             "<Language>ST</Language><EncryptInfo><IsEncrypt>false</IsEncrypt></EncryptInfo>"
                             "<SourceCode>old</SourceCode></POUInfo></STPOUList></SerialPOU>")
    elif suffix == ".scprj":
        flags = bytes.fromhex("0000000000000100000000")
        version = bytes.fromhex("03010102")
        empty = cstring("")
        header = version + empty * 2 + flags + empty * 2
        raw = (cstring("Sysctrl Studio") + cstring("2.5.0.1859") + cstring("Pou") + version
               + cstring("B") + cstring("st.ico") + flags + empty * 2 + bytes(4) + empty * 2
               + cstring("Vdt") + header + bytes(4) + cstring("St") + header + cstring("old"))
        path.write_bytes(wrapped(raw))
    else:
        # The two native suites use the same module names; load each fixture in its own interpreter.
        folder, factory = ("xjp", "project_bytes") if suffix == ".xjp" else ("hechuan-hmi", "fixture")
        code = f"from test_writer import {factory}; import sys; sys.stdout.buffer.write({factory}())"
        path.write_bytes(subprocess.check_output([sys.executable, "-X", "utf8", "-c", code], cwd=ROOT/folder))


class OfflineCommands(unittest.TestCase):
    def cli(self, folder, *args, success=True):
        proc = subprocess.run([sys.executable, "-X", "utf8", str(CLI), *map(str, args)], cwd=folder,
                              capture_output=True, text=True, encoding="utf-8")
        if success:
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return json.loads(proc.stdout)
        self.assertNotEqual(proc.returncode, 0)
        self.assertNotIn("Traceback", proc.stderr)
        return proc.stderr

    def check_format(self, folder, suffix):
        source = folder / ("原工程" + suffix.upper())
        make_project(source)
        before = source.read_bytes()
        snapshot = self.cli(folder, "inspect", source)
        digest = hashlib.sha256(before).hexdigest()
        self.assertEqual(snapshot["source_sha256"], digest)
        plan_dir = folder / "清单"
        plan_dir.mkdir()
        plan = plan_dir / "修改.json"
        value = "改后的文字"
        manifest = {"source_sha256": digest}
        if suffix in (".xdp", ".scprj"):
            (plan_dir / "正文.st").write_text(value, encoding="utf-8")
            manifest["st"] = [{"block": "B", "source_file": "正文.st"}]
            if suffix == ".xdp":
                manifest["config"] = [dict(member="prjinfo.xmd", path="./ProjectDesc[1]", old="demo", value="测试")]
            old = "old"
        else:
            field = "text:0" if suffix == ".xjp" else "text:0:0"
            record = next(row for row in snapshot["fields"] if row["field"] == field)
            edit = {k: record[k] for k in ("page", "object_id", "field")}
            old = record["value"]
            manifest["edits"] = [dict(edit, expected=old, value=value)]
        plan.write_text(json.dumps(manifest), encoding="utf-8")
        flags = ["--changes", plan]
        preview = self.cli(folder, "preview", source, *flags)
        changes = preview["changes"]
        self.assertTrue(any(row.get("before") == old and row.get("after") == value for row in changes))
        if suffix == ".xdp":
            self.assertEqual([(r["operation"], r["before"], r["after"]) for r in preview["targets"]],
                             [("st", old, value), ("config", "demo", "测试")])
        self.assertEqual(set(folder.iterdir()), {source, plan_dir})
        self.assertEqual(source.read_bytes(), before)
        self.assertEqual(preview["verification"]["offline_compile"], "not_run")
        output = folder / "新副本" / ("copy" + suffix)
        result = self.cli(folder, "apply", source, *flags, "--out", output)
        self.assertEqual(Path(result["output_path"]), output)
        self.assertEqual(source.read_bytes(), before)
        copied = output.read_bytes()
        reopened = self.cli(folder, "inspect", output)
        self.assertEqual(reopened["source_sha256"], hashlib.sha256(copied).hexdigest())
        if suffix in (".xdp", ".scprj"):
            self.assertIn(hashlib.sha256(value.encode()).hexdigest(), [r.get("block_sha256") for r in reopened["programs"]])
        else:
            self.assertTrue(any(all(row[k] == v for k, v in edit.items()) and row["value"] == value
                                for row in reopened["fields"]))
        self.cli(folder, "apply", source, *flags, "--out", output, success=False)
        self.assertEqual(output.read_bytes(), copied)
        source.write_bytes(copied)
        stale = folder / "stale" / output.name
        self.cli(folder, "preview", source, *flags, success=False)
        self.cli(folder, "apply", source, *flags, "--out", stale, success=False)
        self.assertFalse(stale.exists())
        self.assertEqual(source.read_bytes(), copied)

    def round_trip(self, suffix):
        with tempfile.TemporaryDirectory() as folder:
            self.check_format(Path(folder), suffix)

    def test_xdp(self):
        self.round_trip(".xdp")

    def test_scprj(self):
        self.round_trip(".scprj")

    def test_xjp(self):
        self.round_trip(".xjp")

    def test_hechuan_hmi(self):
        self.round_trip(".hmi")

    def test_hmi_array_and_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / "source.xjp"
            make_project(source)
            snapshot = self.cli(folder, "inspect", source)
            item = dict(page=1, object_id="0", field="text:0", value="new")
            plan = folder / "edits.json"
            plan.write_text(json.dumps([item]))
            args = ["preview", source, "--changes", plan]
            self.cli(folder, *args, success=False)
            self.cli(folder, *args, "--expected-sha256", snapshot["source_sha256"])
            plan.write_text(json.dumps(dict(source_sha256=snapshot["source_sha256"], edits=[item])))
            self.cli(folder, *args, "--expected-sha256", "0"*64, success=False)
            item["expected"] = "wrong old value"
            plan.write_text(json.dumps([item]))
            self.cli(folder, *args, "--expected-sha256", snapshot["source_sha256"], success=False)
