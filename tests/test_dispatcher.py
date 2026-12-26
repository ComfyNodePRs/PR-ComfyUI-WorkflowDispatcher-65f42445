import importlib
import json
import math
import os
import sys
import tempfile
import unittest
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
package = importlib.import_module(ROOT.name)
queue = package.instruction_queue
WorkflowDispatcher = package.NODE_CLASS_MAPPINGS["WorkflowDispatcher"]


def publish_batch(directory, publisher):
    records = []
    for index in range(8):
        prompt = f"{publisher}-{index}"
        path = queue.publish({"prompt": prompt, "output_folder": str(directory)}, directory)
        records.append((path.name, prompt))
    return records


class DispatcherTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.data = self.root / "data"
        self.folder = str(self.root / "第1話" / "images")
        location = patch.object(queue, "DATA_DIR", self.data)
        location.start()
        self.addCleanup(location.stop)
        self.node = WorkflowDispatcher()
        self.inputs = dict(
            model_before_lora=object(),
            model_after_lora=object(),
            clip_before_lora=object(),
            clip_after_lora=object(),
            prompt="base",
            lora_prompt="trigger",
            output_folder="normal",
        )

    def dispatch(self, **overrides):
        return self.node.dispatch(**{**self.inputs, **overrides})

    def publish(self, prompt="request", **options):
        content = {"prompt": prompt, "output_folder": self.folder, **options}
        return queue.publish(content, self.data)

    def test_switch_pairs_fifo_and_return_to_normal(self):
        after = (self.inputs["model_after_lora"], self.inputs["clip_after_lora"])
        before = (self.inputs["model_before_lora"], self.inputs["clip_before_lora"])
        normal = (*after, "base, trigger", "normal", None)
        self.assertEqual(self.dispatch(apply_lora_to_instruction=False), normal)
        first = self.publish("A", apply_lora=False, filename="Scene01")
        second = self.publish("B", apply_lora=True, direct_output=False, filename="第2話")
        os.utime(second, (1000000000, 1000000000))
        self.assertTrue(math.isnan(self.node.IS_CHANGED(**self.inputs)))
        self.assertTrue(first.exists())
        self.assertEqual(self.dispatch(), (*before, "A", "*" + self.folder, "Scene01"))
        self.assertFalse(first.exists())
        self.assertTrue(second.exists())
        self.assertEqual(
            self.dispatch(apply_lora_to_instruction=False),
            (*after, "B, trigger", self.folder, "第2話"),
        )
        self.assertEqual(self.dispatch(), normal)

    def test_filename_is_null_unless_requested(self):
        self.assertEqual(self.node.RETURN_NAMES[-2:], ("output_folder", "filename"))
        self.assertEqual(self.node.RETURN_TYPES[-1], "STRING")
        self.publish(filename="Scene01")
        self.publish()
        self.assertEqual(self.dispatch()[4], "Scene01")
        self.assertIsNone(self.dispatch()[4])
        for value in (None, "", "   "):
            self.publish(filename=value)
            self.assertIsNone(self.dispatch()[4])
        self.publish(filename=123)
        with self.assertLogs(level="WARNING"):
            self.assertEqual(self.dispatch()[2:], ("request, trigger", "*" + self.folder, None))

    def test_clip_inputs_can_be_omitted_independently(self):
        clip_inputs = ("clip_before_lora", "clip_after_lora")
        schema = self.node.INPUT_TYPES()
        for name in clip_inputs:
            self.assertEqual(schema["optional"][name], ("CLIP",))
            self.assertNotIn(name, schema["required"])

        base_inputs = {name: value for name, value in self.inputs.items() if name not in clip_inputs}
        for connected in ((), ("clip_before_lora",), ("clip_after_lora",)):
            with self.subTest(connected=connected):
                inputs = {**base_inputs, **{name: self.inputs[name] for name in connected}}
                after = (inputs["model_after_lora"], inputs.get("clip_after_lora"))
                before = (inputs["model_before_lora"], inputs.get("clip_before_lora"))
                normal = (*after, "base, trigger", "normal", None)
                self.assertEqual(self.node.dispatch(**inputs), normal)

                self.publish("A", apply_lora=False, filename="Scene01")
                self.publish("B", apply_lora=True)
                self.assertEqual(
                    self.node.dispatch(**inputs), (*before, "A", "*" + self.folder, "Scene01")
                )
                self.assertEqual(
                    self.node.dispatch(**inputs), (*after, "B, trigger", "*" + self.folder, None)
                )
                self.assertEqual(self.node.dispatch(**inputs), normal)

    def test_empty_prompt_and_ui_defaults(self):
        self.publish("")
        result = self.dispatch(apply_lora_to_instruction=False, direct_output_for_instruction=False)
        self.assertEqual(
            result, (self.inputs["model_before_lora"], self.inputs["clip_before_lora"], "", self.folder, None)
        )
        self.publish("")
        self.assertEqual(self.dispatch()[2], "trigger")
        self.assertEqual(self.dispatch(lora_prompt="")[2], "base")

    def test_direct_output_precedence(self):
        for marked, options, expected in [
            (True, {}, True),
            (True, {"direct_output": True}, True),
            (True, {"direct_output": False}, False),
            (False, {"direct_output": True}, True),
            (False, {}, False),
        ]:
            with self.subTest(marked=marked, options=options):
                self.publish(output_folder=("*" if marked else "") + self.folder, **options)
                result = self.dispatch(direct_output_for_instruction=False)
                self.assertEqual(result[3], ("*" if expected else "") + self.folder)

    def test_invalid_optional_values_warn_and_fall_back(self):
        self.publish(output_folder="*" + self.folder, apply_lora=1, direct_output="false")
        with self.assertLogs(level="WARNING") as log:
            result = self.dispatch(apply_lora_to_instruction=False, direct_output_for_instruction=False)
        self.assertEqual(len(log.records), 2)
        self.assertEqual(result[2:], ("request", "*" + self.folder, None))

    def test_bad_data_removed_unpublished_files_ignored(self):
        self.data.mkdir()
        ignored = [self.data / "publish.tmp", self.data / "other.json"]
        for path in ignored:
            path.write_text("{}")
        for bad in ("{", "[]", "{}", '{"prompt":null}', '{"prompt":"x","output_folder":2}'):
            self.publish().write_text(bad)
        self.publish().write_bytes(b"\xff")
        for folder in ("", "relative", "*", "*relative", "**" + self.folder, "C:images"):
            self.publish(output_folder=folder)
        self.publish("valid", unknown=True)
        with self.assertLogs(level="ERROR"):
            self.assertEqual(self.dispatch()[2], "valid, trigger")
        self.assertEqual(queue.snapshot(self.data), [])
        self.assertTrue(all(path.exists() for path in ignored))

    def test_read_and_delete_failures_skip_without_consuming(self):
        locked = self.publish("locked")
        retained = self.publish("retained")
        self.publish("success")
        read = queue.read_instruction
        unlink = Path.unlink

        def try_read(path):
            if path == locked:
                raise PermissionError("busy")
            return read(path)

        def try_unlink(path):
            if path == retained:
                raise PermissionError("busy")
            unlink(path)

        with patch.object(queue, "read_instruction", try_read), patch.object(Path, "unlink", try_unlink):
            with self.assertLogs(level="ERROR"):
                self.assertEqual(self.dispatch()[2], "success, trigger")
        self.assertEqual(queue.snapshot(self.data), [locked, retained])

    def test_lock_timeout_falls_back_and_keeps_instruction(self):
        pending = self.publish()
        with queue._queue_lock(self.data, 1), self.assertLogs(level="ERROR"):
            self.assertEqual(self.dispatch()[2], "base, trigger")
        self.assertTrue(pending.exists())

    def test_hard_links_and_directories_are_excluded(self):
        folder = self.publish()
        folder.unlink()
        folder.mkdir()
        link = self.publish()
        outside = self.root / "outside.json"
        os.link(link, outside)
        self.publish("valid")
        self.assertEqual(self.dispatch()[2], "valid, trigger")
        self.assertTrue(link.samefile(outside) and folder.is_dir())

    def test_symbolic_link_is_ignored_before_reading(self):
        link = self.publish()
        outside = self.root / "outside.json"
        link.rename(outside)
        try:
            link.symlink_to(outside)
        except OSError as exc:
            if getattr(exc, "winerror", None) != 1314:
                raise
            # Windows without the symlink privilege still reports reparse attributes.
            from types import SimpleNamespace
            import stat

            info = SimpleNamespace(
                st_mode=stat.S_IFREG, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT
            )
            with patch.object(Path, "lstat", return_value=info):
                self.assertIsNone(queue.read_instruction(link))
        else:
            self.assertEqual(self.dispatch()[2], "base, trigger")
            self.assertTrue(outside.exists() and link.is_symlink())

    def test_missing_or_corrupt_sequence_stops_publisher(self):
        first = self.publish()
        sequence = self.data / "queue.seq"
        sequence.unlink()
        with self.assertRaises(ValueError):
            self.publish()
        sequence.write_text("broken")
        with self.assertRaises(ValueError):
            self.publish()
        self.assertEqual(queue.snapshot(self.data), [first])
        self.assertFalse(list(self.data.glob("*.tmp")))

    def test_multiple_publishers_and_gap(self):
        self.data.mkdir()
        (self.data / "queue.seq").write_text("2")
        with ProcessPoolExecutor(max_workers=3) as pool:
            jobs = [pool.submit(publish_batch, self.data, index) for index in range(3)]
            records = sorted(record for job in jobs for record in job.result())
        self.assertEqual([int(name[:20]) for name, _ in records], list(range(3, 27)))
        for name, prompt in records:
            self.assertEqual(json.loads((self.data / name).read_text())["prompt"], prompt)
            self.assertEqual(self.dispatch(lora_prompt="")[2], prompt)
        self.assertFalse(queue.snapshot(self.data))
