#!/usr/bin/env -S uv run --script
"""Tests for scripts/waas-migrate-0.8.py, the WaaS 0.7 -> 0.8 converter.

Run: uv run scripts/tests/test_waas_migrate.py

Every converted fixture is validated against the shipped v1alpha2 CRD
schemas (crd-schemas/waas.xorhub.io/), made strict like kubectl's
default field validation: an unknown field fails.
"""
# /// script
# requires-python = ">=3.9"
# dependencies = ["pyyaml==6.0.3", "jsonschema==4.25.1"]
# ///
from __future__ import annotations

import copy
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import jsonschema
import yaml

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "waas-migrate-0.8.py"
FIXTURES = HERE / "fixtures"
SCHEMAS = HERE.parent.parent / "crd-schemas" / "waas.xorhub.io"

sys.dont_write_bytecode = True  # no __pycache__ next to the shipped script
_spec = importlib.util.spec_from_file_location("waas_migrate", SCRIPT)
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)

KINDS = ["WorkspaceImage", "WorkspacePolicy", "WorkspaceTemplate", "Workspace"]


def strict(schema):
    """Refuse unknown fields where the CRD schema lists properties."""
    schema = copy.deepcopy(schema)

    def walk(node):
        if isinstance(node, dict):
            if (
                "properties" in node
                and "additionalProperties" not in node
                and not node.get("x-kubernetes-preserve-unknown-fields")
            ):
                node["additionalProperties"] = False
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(schema)
    return schema


VALIDATORS = {
    kind: jsonschema.Draft7Validator(
        strict(json.loads((SCHEMAS / f"{kind.lower()}_v1alpha2.json").read_text()))
    )
    for kind in KINDS
}


def schema_errors(obj):
    return [e.message for e in VALIDATORS[obj["kind"]].iter_errors(obj)]


def run(*args, stdin=None):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        input=stdin,
        capture_output=True,
        text=True,
    )


def convert_fixture(name):
    proc = run(str(FIXTURES / name))
    return list(yaml.safe_load_all(proc.stdout)), proc


def load(name):
    return [d for d in yaml.safe_load_all((FIXTURES / name).read_text()) if d]


def findings(obj):
    """Findings of an in-process conversion, as (level, path) pairs."""
    _, found = mig.convert(copy.deepcopy(obj))
    return {(f.level, f.path) for f in found}


INPUT_FIXTURES = sorted(
    p.name for p in FIXTURES.glob("*.yaml") if not p.name.endswith(".expected.yaml")
)


class GoldenOutputs(unittest.TestCase):
    def assert_golden(self, name, exit_code):
        proc = run(str(FIXTURES / name))
        self.assertEqual(proc.returncode, exit_code, proc.stderr)
        # Text, not dicts: key order (homeVolume where the home fields were,
        # config/options after the entry's own keys) is part of the output.
        self.assertEqual(proc.stdout, (FIXTURES / name.replace(".yaml", ".expected.yaml")).read_text())

    def test_list_of_all_kinds(self):
        self.assert_golden("list-all-kinds.yaml", 0)

    def test_full_template_moves_every_field(self):
        self.assert_golden("template-full.yaml", 0)

    def test_legacy_templates_get_the_synthesized_protocol(self):
        self.assert_golden("templates-legacy-no-protocols.yaml", 0)


class TemplateConversion(unittest.TestCase):
    def test_config_is_a_literal_block_and_sidebar_a_string(self):
        docs, proc = convert_fixture("template-full.yaml")
        self.assertIn("config: |", proc.stdout)
        options = docs[0]["spec"]["protocols"][0]["options"]
        self.assertEqual(options, {"showSidebar": "true"})
        self.assertIsInstance(options["showSidebar"], str)

    def test_sidebar_false_needs_no_option(self):
        tpl = load("template-full.yaml")[0]
        tpl["spec"]["kasmvncShowSidebar"] = False
        out, _ = mig.convert(tpl)
        self.assertNotIn("options", out["spec"]["protocols"][0])

    def test_legacy_templates_are_reported_check(self):
        for tpl in load("templates-legacy-no-protocols.yaml"):
            self.assertIn(("check", "spec.protocols"), findings(tpl))

    def test_port_is_dropped_when_protocols_are_declared(self):
        tpl = load("template-full.yaml")[0]
        self.assertIn(("converted", "spec.port"), findings(tpl))

    def test_kasmvnc_fields_without_kasmvnc_entry_are_dropped(self):
        docs, proc = convert_fixture("template-kasmvncconfig-no-entry.yaml")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        spec = docs[0]["spec"]
        self.assertNotIn("kasmvncConfig", spec)
        self.assertNotIn("kasmvncShowSidebar", spec)
        self.assertEqual(spec["protocols"], [{"default": True, "name": "vnc", "port": 5901}])
        self.assertEqual(spec["homeVolume"], {"mountPath": "/home/waas_user"})
        found = findings(load("template-kasmvncconfig-no-entry.yaml")[0])
        self.assertIn(("check", "spec.kasmvncConfig"), found)
        self.assertIn(("check", "spec.kasmvncShowSidebar"), found)

    def test_kasmvnc_combined_with_vnc_is_must_fix(self):
        docs, proc = convert_fixture("template-kasmvnc-plus-vnc.yaml")
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertIn(("must-fix", "spec.protocols"), findings(load("template-kasmvnc-plus-vnc.yaml")[0]))
        kasm = docs[0]["spec"]["protocols"][0]
        self.assertEqual(kasm["config"], "desktop:\n  allow_resize: true\n")

    def test_empty_storage_class_is_dropped_and_reported(self):
        docs, proc = convert_fixture("template-storageclass-empty.yaml")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            docs[0]["spec"]["homeVolume"],
            {"volumeClaimTemplate": {"spec": {"resources": {"requests": {"storage": "50Gi"}}}}},
        )
        self.assertIn(("check", "spec.storageClassName"), findings(load("template-storageclass-empty.yaml")[0]))
        self.assertIn("default class", proc.stderr)

    def test_kasmvnc_default_home_path_is_reported_not_set(self):
        docs, proc = convert_fixture("template-kasmvnc-default-home.yaml")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("homeVolume", docs[0]["spec"])
        self.assertIn(("check", "spec.homeVolume.mountPath"), findings(load("template-kasmvnc-default-home.yaml")[0]))
        self.assertIn("/home/kasm-user", proc.stderr)
        self.assertIn("homeVolume.mountPath: /home/waas_user", proc.stderr)

    def test_managed_env_on_kasmvnc_is_must_fix(self):
        docs, proc = convert_fixture("template-managed-env.yaml")
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertEqual(docs[0]["spec"]["env"], load("template-managed-env.yaml")[0]["spec"]["env"])
        self.assertIn(("must-fix", "spec.env[KASM_SVC_AUDIO]"), findings(load("template-managed-env.yaml")[0]))

    def test_unknown_protocol_is_must_fix(self):
        docs, proc = convert_fixture("template-ssh.yaml")
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertIn(("must-fix", "spec.protocols[ssh]"), findings(load("template-ssh.yaml")[0]))

    def test_plain_templates_only_change_api_version(self):
        docs, proc = convert_fixture("template-plain.yaml")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for out, src in zip(docs, load("template-plain.yaml")):
            self.assertEqual(out["apiVersion"], "waas.xorhub.io/v1alpha2")
            self.assertEqual(out["spec"], src["spec"])
            self.assertEqual({lvl for lvl, _ in findings(src)} - {"converted"}, set())


class AmbiguousStrings(unittest.TestCase):
    """Strings kubectl (sigs.k8s.io/yaml) would read as non-strings unquoted."""

    VALUES = ["Y", "y", "N", "n", "1e3", "+1e3", ".5e3", "1E5", "0o17", "0O17", "on", "off",
              "yes", "no", "true", "null", "~", "0123", "10Gi", "1.10", "1.0"]

    def test_every_ambiguous_string_is_quoted(self):
        proc = run(str(FIXTURES / "template-ambiguous-strings.yaml"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        annotations, labels = proc.stdout.split("  labels:")
        for i, value in enumerate(self.VALUES):
            if value == "10Gi":  # a string for every reader: plain is fine, the reload test covers it
                continue
            with self.subTest(value):
                quoted = (f"'{value}'", f'"{value}"')
                self.assertTrue(any(f"\n    value: {q}\n" in proc.stdout for q in quoted), f"env S{i:02}")
                self.assertTrue(any(f"\n    example.com/s{i:02}: {q}\n" in annotations for q in quoted),
                                f"annotation s{i:02}")
        self.assertIn("\n    example.com/s00: 'Y'\n", labels)
        self.assertIn("\n    example.com/s08: '0o17'\n", labels)

    def test_strings_survive_a_reload(self):
        src = load("template-ambiguous-strings.yaml")[0]
        out = list(yaml.safe_load_all(run(str(FIXTURES / "template-ambiguous-strings.yaml")).stdout))[0]
        self.assertEqual([e["value"] for e in out["spec"]["env"]], self.VALUES)
        self.assertEqual(out["spec"]["env"], src["spec"]["env"])
        self.assertEqual(out["metadata"]["labels"], src["metadata"]["labels"])
        self.assertEqual(out["metadata"]["annotations"], src["metadata"]["annotations"])


class MalformedInput(unittest.TestCase):
    """User data never produces a traceback; the other objects still convert."""

    GOOD = "---\n" + (FIXTURES / "workspace-valuefrom.yaml").read_text()

    def convert_text(self, text):
        proc = run("-", stdin=text + self.GOOD)
        self.assertNotIn("Traceback", proc.stderr)
        docs = list(yaml.safe_load_all(proc.stdout))
        self.assertEqual(docs[-1]["apiVersion"], "waas.xorhub.io/v1alpha2", "the good object was not converted")
        return docs[0], proc

    def test_null_spec_template(self):
        out, _ = self.convert_text(
            "apiVersion: waas.xorhub.io/v1alpha1\nkind: WorkspaceTemplate\nmetadata: {name: t}\nspec: null\n")
        self.assertEqual(out["apiVersion"], "waas.xorhub.io/v1alpha2")
        self.assertEqual(out["spec"]["protocols"], [{"name": "vnc", "port": 5901, "default": True}])

    def test_null_metadata(self):
        out, _ = self.convert_text(
            "apiVersion: waas.xorhub.io/v1alpha1\nkind: Workspace\nmetadata: null\nspec: {owner: o}\n")
        self.assertEqual(out["apiVersion"], "waas.xorhub.io/v1alpha2")

    def assert_reported(self, text):
        out, proc = self.convert_text(text)
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertIn("must-fix  malformed", proc.stderr)
        self.assertEqual(out, yaml.safe_load(text), "a malformed object is written unchanged")
        self.assertIn("Objects: 1 converted, 1 malformed (written unchanged), 0 passed through.", proc.stderr)

    def test_non_dict_protocol_entry(self):
        self.assert_reported("apiVersion: waas.xorhub.io/v1alpha1\nkind: WorkspaceTemplate\n"
                             "metadata: {name: t}\nspec: {protocols: [vnc]}\n")

    def test_non_dict_env_entry(self):
        self.assert_reported("apiVersion: waas.xorhub.io/v1alpha1\nkind: WorkspaceTemplate\n"
                             "metadata: {name: t}\nspec: {protocols: [{name: kasmvnc, port: 6901}], env: [A=b]}\n")

    def test_non_dict_overrides(self):
        self.assert_reported("apiVersion: waas.xorhub.io/v1alpha1\nkind: Workspace\n"
                             "metadata: {name: w}\nspec: {overrides: oops}\n")

    def test_non_dict_metadata_is_reported(self):
        self.assert_reported("apiVersion: waas.xorhub.io/v1alpha1\nkind: Workspace\nmetadata: oops\n")

    def test_list_items_not_a_list_exits_1(self):
        proc = run("-", stdin="apiVersion: v1\nkind: List\nitems: 5\n")
        self.assertEqual(proc.returncode, 1)
        self.assertNotIn("Traceback", proc.stderr)


class WorkspaceConversion(unittest.TestCase):
    def test_server_fields_are_stripped_and_identity_kept(self):
        docs, _ = convert_fixture("list-all-kinds.yaml")
        ws = docs[-1]
        self.assertNotIn("status", ws)
        for key in ("uid", "resourceVersion", "generation", "creationTimestamp", "finalizers"):
            self.assertNotIn(key, ws["metadata"])
        self.assertEqual(ws["metadata"]["annotations"]["waas.xorhub.io/username"], "alice")

    def test_last_applied_annotation_is_removed(self):
        docs, _ = convert_fixture("list-all-kinds.yaml")
        self.assertNotIn("annotations", docs[1]["metadata"])

    def test_owner_references_to_v1alpha1_are_removed(self):
        ws = load("workspace-delete-home.yaml")[0]
        ws["metadata"]["ownerReferences"] = [
            {"apiVersion": "waas.xorhub.io/v1alpha1", "kind": "WorkspaceTemplate", "name": "t", "uid": "u"},
            {"apiVersion": "v1", "kind": "ConfigMap", "name": "c", "uid": "v"},
        ]
        out, _ = mig.convert(ws)
        self.assertEqual([r["kind"] for r in out["metadata"]["ownerReferences"]], ["ConfigMap"])

    def test_value_from_override_is_must_fix(self):
        docs, proc = convert_fixture("workspace-valuefrom.yaml")
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertEqual(docs[0]["spec"], load("workspace-valuefrom.yaml")[0]["spec"])
        self.assertIn(
            ("must-fix", "spec.overrides.env[VNC_PW].valueFrom"),
            findings(load("workspace-valuefrom.yaml")[0]),
        )

    def test_delete_home_is_removed_and_must_fix(self):
        docs, proc = convert_fixture("workspace-delete-home.yaml")
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertEqual(docs[0]["metadata"]["annotations"], {"waas.xorhub.io/username": "carol"})
        self.assertIn(
            "kubectl annotate workspace.waas.xorhub.io -n waas ws-carol1 waas.xorhub.io/delete-home-",
            proc.stderr,
        )
        self.assertIn(("must-fix", "metadata.annotations[waas.xorhub.io/delete-home]"),
                      findings(load("workspace-delete-home.yaml")[0]))

    def test_delete_home_other_than_true_is_only_removed(self):
        ws = load("workspace-delete-home.yaml")[0]
        ws["metadata"]["annotations"]["waas.xorhub.io/delete-home"] = "false"
        proc = run("-", stdin=yaml.safe_dump(ws))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(yaml.safe_load(proc.stdout)["metadata"]["annotations"], {"waas.xorhub.io/username": "carol"})
        self.assertIn(("converted", "metadata.annotations[waas.xorhub.io/delete-home]"), findings(ws))
        self.assertNotIn("kubectl annotate", proc.stderr)


class HelmOwned(unittest.TestCase):
    """Objects a Helm release created are converted, kept, and flagged check."""

    def test_each_helm_marker_is_a_check_and_others_are_not(self):
        policy, template, workspace = load("helm-owned.yaml")
        image = load("list-all-kinds.yaml")[0]["items"][0]  # annotation and label
        for obj in (policy, template, image):
            with self.subTest(obj["kind"]):
                self.assertIn(("check", "metadata"), findings(obj))
        self.assertNotIn(("check", "metadata"), findings(workspace))

    def test_report_names_the_release_and_the_action(self):
        docs, proc = convert_fixture("helm-owned.yaml")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("owned by Helm release my-templates", proc.stderr)
        self.assertIn("owned by a Helm release (label app.kubernetes.io/managed-by: Helm)", proc.stderr)
        self.assertIn("if that release's chart (re)creates it, remove it from the converted file before applying",
                      proc.stderr)
        self.assertNotIn("0.8 chart", proc.stderr)  # a user's own chart may own it
        self.assertEqual(proc.stderr.count("Helm release"), 2)
        self.assertEqual(run(str(FIXTURES / "list-all-kinds.yaml")).stderr.count("owned by Helm release waas"), 1)

    def test_helm_objects_are_kept_with_their_metadata(self):
        docs, _ = convert_fixture("helm-owned.yaml")
        self.assertEqual([d["kind"] for d in docs], ["WorkspacePolicy", "WorkspaceTemplate", "Workspace"])
        for out, src in zip(docs, load("helm-owned.yaml")):
            self.assertEqual(out["metadata"], src["metadata"])


class Cli(unittest.TestCase):
    def test_output_order_is_images_policies_templates_workspaces(self):
        docs = load("list-all-kinds.yaml")[0]["items"]
        text = yaml.safe_dump_all(list(reversed(docs)))
        proc = run("-", stdin=text)
        self.assertEqual([d["kind"] for d in yaml.safe_load_all(proc.stdout)], KINDS)

    def test_stdin_equals_file_input(self):
        path = FIXTURES / "list-all-kinds.yaml"
        self.assertEqual(run("-", stdin=path.read_text()).stdout, run(str(path)).stdout)

    def test_several_files_are_merged(self):
        proc = run(str(FIXTURES / "workspace-valuefrom.yaml"), str(FIXTURES / "template-full.yaml"))
        kinds = [d["kind"] for d in yaml.safe_load_all(proc.stdout)]
        self.assertEqual(kinds, ["WorkspaceTemplate", "Workspace"])

    def test_output_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "converted.yaml"
            proc = run(str(FIXTURES / "template-full.yaml"), "-o", str(out))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout, "")
            self.assertEqual(list(yaml.safe_load_all(out.read_text())), load("template-full.expected.yaml"))

    def test_output_equal_to_an_input_is_refused(self):
        # The raw export is the user's backup: never overwrite an input.
        with tempfile.TemporaryDirectory() as tmp:
            export = Path(tmp) / "export.yaml"
            original = (FIXTURES / "template-full.yaml").read_text()
            export.write_text(original)
            for output in (str(export), str(Path(tmp) / "." / "export.yaml")):
                with self.subTest(output):
                    proc = run(str(FIXTURES / "workspace-valuefrom.yaml"), str(export), "-o", output)
                    self.assertEqual(proc.returncode, 1, proc.stderr)
                    self.assertIn("is also an input", proc.stderr)
                    self.assertEqual(export.read_text(), original)

    def test_output_written_even_with_must_fix(self):
        docs, proc = convert_fixture("workspace-delete-home.yaml")
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(len(docs), 1)

    def test_passthrough_is_untouched(self):
        docs, proc = convert_fixture("passthrough.yaml")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(docs, load("passthrough.yaml"))
        self.assertIn("passed through", proc.stderr)

    def test_report_summary(self):
        _, proc = convert_fixture("workspace-delete-home.yaml")
        self.assertIn("Workspace/waas/ws-carol1", proc.stderr)
        self.assertIn("1 must-fix", proc.stderr)

    def test_usage_and_parse_errors_exit_1(self):
        self.assertEqual(run().returncode, 1)
        self.assertEqual(run(str(FIXTURES / "missing.yaml")).returncode, 1)
        self.assertEqual(run("-", stdin="a: [unclosed\n").returncode, 1)
        self.assertEqual(run("-", stdin="just a string\n").returncode, 1)

    def test_second_run_passes_v1alpha2_output_through(self):
        for name in INPUT_FIXTURES:
            with self.subTest(name):
                first = run(str(FIXTURES / name))
                second = run("-", stdin=first.stdout)
                self.assertEqual(second.returncode, 0, second.stderr)
                self.assertEqual(second.stdout, first.stdout)

    def test_conversion_is_byte_identical_across_runs(self):
        # Separate processes get different hash seeds: set or hash ordering would show.
        for name in INPUT_FIXTURES:
            with self.subTest(name):
                first, second = run(str(FIXTURES / name)), run(str(FIXTURES / name))
                self.assertEqual((second.stdout, second.stderr), (first.stdout, first.stderr))

    def test_printed_export_command_uses_qualified_resource_names(self):
        self.assertIn(
            "kubectl get workspaceimages.waas.xorhub.io,workspacepolicies.waas.xorhub.io,"
            "workspacetemplates.waas.xorhub.io,workspaces.waas.xorhub.io",
            run("--help").stdout,
        )


class SchemaValidation(unittest.TestCase):
    # ssh is outside the CRD enum: the schema itself refuses it.
    SCHEMA_INVALID = {"template-ssh.yaml"}

    def test_every_converted_object_validates(self):
        for name in INPUT_FIXTURES:
            docs, _ = convert_fixture(name)
            for obj in docs:
                if obj.get("apiVersion") != "waas.xorhub.io/v1alpha2":
                    continue
                with self.subTest(name, obj=obj["metadata"]["name"]):
                    errors = schema_errors(obj)
                    if name in self.SCHEMA_INVALID:
                        self.assertTrue(errors)
                    else:
                        self.assertEqual(errors, [])

    def test_strict_schema_refuses_a_leftover_field(self):
        tpl = load("template-full.expected.yaml")[0]
        tpl["spec"]["kasmvncConfig"] = "x"
        self.assertTrue(schema_errors(tpl))


if __name__ == "__main__":
    unittest.main()
