#!/usr/bin/env -S uv run --script
"""Convert a WaaS 0.7 export (waas.xorhub.io/v1alpha1) to WaaS 0.8 (v1alpha2).

Scope: a best-effort, offline helper. It converts the WaaS custom resources
only; it never contacts the cluster and does not upgrade WaaS itself. The 0.8
admission webhook remains the authority on what the cluster accepts.

Usage:
  kubectl get workspaceimages.waas.xorhub.io,workspacepolicies.waas.xorhub.io,workspacetemplates.waas.xorhub.io,workspaces.waas.xorhub.io \\
    -A -o yaml > export.yaml
  uv run --script waas-migrate-0.8.py export.yaml -o converted.yaml

Reads files or "-" (stdin): a `kind: List`, multi-document YAML or single
objects. Writes multi-document YAML ready for `kubectl apply` (images,
policies, templates, then workspaces) to stdout or -o FILE, and a report
on stderr. Objects that are not WaaS v1alpha1 pass through unchanged.

Report levels: converted (informational), check (converted, review it;
for example an object a Helm release owns), must-fix (the 0.8 admission
webhook refuses the object, or the live cluster needs an action before
the Workspaces are deleted).

Exit codes: 0 converted, nothing to fix by hand; 2 output written but
must-fix items remain; 1 usage, read or parse error.

Migration guide ("Upgrading to 0.8"):
https://github.com/XoRHub/website/blob/main/docs/installation/upgrade-0.8.md
"""
# Inline metadata (PEP 723): `uv run --script` installs pyyaml on its own;
# plain `python3` works too when PyYAML is installed.
# /// script
# requires-python = ">=3.9"
# dependencies = ["pyyaml==6.0.3"]
# ///
from __future__ import annotations

import argparse
import copy
import os
import re
import sys
from collections import Counter
from typing import NamedTuple

import yaml

GROUP = "waas.xorhub.io"
OLD_API = f"{GROUP}/v1alpha1"
NEW_API = f"{GROUP}/v1alpha2"
KIND_ORDER = ("WorkspaceImage", "WorkspacePolicy", "WorkspaceTemplate", "Workspace")
PROTOCOLS = ("vnc", "rdp", "kasmvnc")

# Best effort: env names the operator owns on kasmvnc containers, copied from
# waas operator/pkg/protocolrules/protocolrules.go (kasmcfg.ManagedEnvNames,
# list in operator/pkg/kasmcfg/kasmcfg.go). It may lag; the 0.8 webhook is the
# authority and names the exact env names when it refuses a template.
KASMVNC_MANAGED_ENV = (
    "KASM_SVC_AUDIO",
    "KASM_SVC_AUDIO_INPUT",
    "KASM_SVC_UPLOADS",
    "KASM_SVC_GAMEPAD",
    "KASM_SVC_WEBCAM",
    "KASM_SVC_PRINTER",
    "KASM_SVC_SMARTCARD",
    "PULSE_SERVER",
)

SERVER_METADATA = (
    "uid",
    "resourceVersion",
    "generation",
    "creationTimestamp",
    "managedFields",
    "selfLink",
    "deletionTimestamp",
    "deletionGracePeriodSeconds",
    "finalizers",
)
LAST_APPLIED = "kubectl.kubernetes.io/last-applied-configuration"
DELETE_HOME = "waas.xorhub.io/delete-home"
HELM_RELEASE = "meta.helm.sh/release-name"
MANAGED_BY = "app.kubernetes.io/managed-by"
HOME_KEYS = ("homeSize", "storageClassName", "homeMountPath", "homeVolume")

CONVERTED, CHECK, MUST_FIX = "converted", "check", "must-fix"


class Finding(NamedTuple):
    level: str
    path: str
    message: str


def convert(obj: dict) -> tuple[dict, list[Finding]]:
    """Convert one v1alpha1 WaaS object; return it with its findings."""
    obj = copy.deepcopy(obj)
    found: list[Finding] = []
    obj["apiVersion"] = NEW_API
    strip_server_fields(obj, found)
    check_helm_owned(obj["metadata"], found)
    if obj.get("kind") == "WorkspaceTemplate":
        obj["spec"] = obj.get("spec") or {}
        convert_template(obj["spec"], found)
    elif obj.get("kind") == "Workspace":
        check_workspace(obj, found)
    return obj, found


def strip_server_fields(obj: dict, found: list[Finding]) -> None:
    removed = ["status"] if obj.pop("status", None) is not None else []
    meta = obj["metadata"] = obj.get("metadata") or {}
    for key in SERVER_METADATA:
        if key in meta:
            del meta[key]
            removed.append(f"metadata.{key}")
    if pop_annotation(meta, LAST_APPLIED) is not None:
        removed.append(f"metadata.annotations[{LAST_APPLIED}]")
    refs = meta.get("ownerReferences")
    if refs:
        kept = [r for r in refs if r.get("apiVersion") != OLD_API]
        if len(kept) < len(refs):
            removed.append(f"metadata.ownerReferences to {OLD_API}")
            if kept:
                meta["ownerReferences"] = kept
            else:
                del meta["ownerReferences"]
    if removed:
        found.append(Finding(CONVERTED, ", ".join(removed), "server-populated, removed"))


def check_helm_owned(meta: dict, found: list[Finding]) -> None:
    # Kept on purpose: a user's own chart may own it; only the user knows.
    release = (meta.get("annotations") or {}).get(HELM_RELEASE)
    if release:
        owner = f"Helm release {release}"
    elif (meta.get("labels") or {}).get(MANAGED_BY) == "Helm":
        owner = f"a Helm release (label {MANAGED_BY}: Helm)"
    else:
        return
    found.append(Finding(CHECK, "metadata",
                         f"owned by {owner}: if that release's chart (re)creates it, remove it from the converted "
                         "file before applying, otherwise re-applying this copy overwrites the chart's version"))


def pop_annotation(meta: dict, key: str):
    annotations = meta.get("annotations") or {}
    value = annotations.pop(key, None)
    if "annotations" in meta and not annotations:
        del meta["annotations"]
    return value


def convert_template(spec: dict, found: list[Finding]) -> None:
    protocols = synthesize_protocols(spec, found)
    names = [p.get("name") for p in protocols]
    for name in names:
        if name not in PROTOCOLS:
            found.append(Finding(MUST_FIX, f"spec.protocols[{name}]",
                                 "not a 0.8 protocol (vnc, rdp, kasmvnc): remove the entry"))
    kasm = next((p for p in protocols if p.get("name") == "kasmvnc"), None)
    if kasm and ("vnc" in names or "rdp" in names):
        found.append(Finding(MUST_FIX, "spec.protocols",
                             "kasmvnc cannot be combined with vnc or rdp in 0.8: keep only one of them"))
    move_kasmvnc_fields(spec, kasm, found)
    if kasm:
        for env in spec.get("env") or []:
            if env.get("name") in KASMVNC_MANAGED_ENV:
                found.append(Finding(MUST_FIX, f"spec.env[{env['name']}]",
                                     "operator-managed on kasmvnc templates: remove the entry"))
        if not spec.get("homeMountPath"):
            found.append(Finding(CHECK, "spec.homeVolume.mountPath",
                                 "unset: 0.8 mounts the home of a kasmvnc template at /home/kasm-user "
                                 "(0.7: /home/waas_user); workspaces roll at next resume, data stays. "
                                 "Set homeVolume.mountPath: /home/waas_user to keep the old path"))
    home = convert_home(spec, found)
    # Rebuild to put homeVolume where the old home fields were.
    rebuilt: dict = {}
    for key, value in spec.items():
        if key not in HOME_KEYS:
            rebuilt[key] = value
        elif home and "homeVolume" not in rebuilt:
            rebuilt["homeVolume"] = home
    spec.clear()
    spec.update(rebuilt)


def synthesize_protocols(spec: dict, found: list[Finding]) -> list:
    port = spec.pop("port", None)
    if spec.get("protocols"):
        if port is not None:
            found.append(Finding(CONVERTED, "spec.port",
                                 "removed (0.7 ignored it: the template declares its protocols)"))
        return spec["protocols"]
    # 0.7 synthesized this entry (EffectiveProtocols); 0.8 synthesizes none.
    name, default_port = ("rdp", 3389) if spec.get("os") == "windows" else ("vnc", 5901)
    spec["protocols"] = [{"name": name, "port": port or default_port, "default": True}]
    found.append(Finding(CHECK, "spec.protocols",
                         f"none declared: added {name} on port {port or default_port}, default, "
                         "the entry 0.7 synthesized" + (" (port from spec.port, removed)" if port else "")))
    return spec["protocols"]


def move_kasmvnc_fields(spec: dict, kasm: dict | None, found: list[Finding]) -> None:
    if "kasmvncConfig" in spec:
        config = spec.pop("kasmvncConfig")
        if config and kasm:
            kasm["config"] = config
            found.append(Finding(CONVERTED, "spec.kasmvncConfig", "moved to spec.protocols[kasmvnc].config"))
        elif config:
            found.append(Finding(CHECK, "spec.kasmvncConfig",
                                 "dropped: no kasmvnc protocol entry to carry it (it had no effect in 0.7)"))
        else:
            found.append(Finding(CONVERTED, "spec.kasmvncConfig", "removed (empty)"))
    if "kasmvncShowSidebar" in spec:
        sidebar = spec.pop("kasmvncShowSidebar")
        if sidebar is True and kasm:
            kasm.setdefault("options", {})["showSidebar"] = "true"
            found.append(Finding(CONVERTED, "spec.kasmvncShowSidebar",
                                 'moved to spec.protocols[kasmvnc].options.showSidebar: "true"'))
        elif sidebar is True:
            found.append(Finding(CHECK, "spec.kasmvncShowSidebar",
                                 "dropped: no kasmvnc protocol entry to carry it (it had no effect in 0.7)"))
        else:
            # An absent option hides the sidebar, as false did.
            found.append(Finding(CONVERTED, "spec.kasmvncShowSidebar", "removed (false is the 0.8 default)"))


def convert_home(spec: dict, found: list[Finding]) -> dict:
    """Build the 0.8 homeVolume block from the 0.7 loose fields."""
    claim: dict = {}
    old = spec.get("homeVolume") or {}
    metadata = {k: old[k] for k in ("labels", "annotations") if old.get(k)}
    if metadata:
        claim["metadata"] = metadata
        for key in metadata:
            found.append(Finding(CONVERTED, f"spec.homeVolume.{key}",
                                 f"moved to spec.homeVolume.volumeClaimTemplate.metadata.{key}"))
    pvc: dict = {}
    storage_class = spec.get("storageClassName")
    if storage_class == "":
        found.append(Finding(CHECK, "spec.storageClassName",
                             'dropped the explicit "" (refused by 0.8): new home volumes get the cluster\'s '
                             "default class, while under 0.7 they only bound pre-provisioned class-less "
                             "volumes; re-adopted volumes keep their class"))
    elif storage_class is not None:
        pvc["storageClassName"] = storage_class
        found.append(Finding(CONVERTED, "spec.storageClassName",
                             "moved to spec.homeVolume.volumeClaimTemplate.spec.storageClassName"))
    if spec.get("homeSize") is not None:
        pvc["resources"] = {"requests": {"storage": spec["homeSize"]}}
        found.append(Finding(CONVERTED, "spec.homeSize",
                             "moved to spec.homeVolume.volumeClaimTemplate.spec.resources.requests.storage"))
    if pvc:
        claim["spec"] = pvc
    home: dict = {}
    if spec.get("homeMountPath"):
        home["mountPath"] = spec["homeMountPath"]
        found.append(Finding(CONVERTED, "spec.homeMountPath", "moved to spec.homeVolume.mountPath"))
    if claim:
        home["volumeClaimTemplate"] = claim
    return home


def check_workspace(obj: dict, found: list[Finding]) -> None:
    meta = obj["metadata"]
    value = pop_annotation(meta, DELETE_HOME)
    path = f"metadata.annotations[{DELETE_HOME}]"
    if value == "true":
        ns = f"-n {meta['namespace']} " if meta.get("namespace") else ""
        found.append(Finding(MUST_FIX, path,
                             "deleting this Workspace deletes its home volume; removed from the output. "
                             "BEFORE deleting any Workspace, run on the live cluster: "
                             f"kubectl annotate workspace.{GROUP} {ns}{meta.get('name')} {DELETE_HOME}-"))
    elif value is not None:
        found.append(Finding(CONVERTED, path, f'removed (value "{value}" deletes nothing: only "true" does)'))
    overrides = (obj.get("spec") or {}).get("overrides") or {}
    for env in overrides.get("env") or []:
        if "valueFrom" in env:
            found.append(Finding(MUST_FIX, f"spec.overrides.env[{env.get('name')}].valueFrom",
                                 "refused for every caller: use a literal value or remove the entry"))


def load_objects(text: str, source: str) -> list[dict]:
    objects = []
    for doc in yaml.safe_load_all(text):
        if doc is None:
            continue
        items = doc.get("items") if isinstance(doc, dict) and str(doc.get("kind", "")).endswith("List") else [doc]
        if not isinstance(items, (list, type(None))):
            raise ValueError(f"{source}: items of a List is not a list: {items!r:.60}")
        for item in items or []:
            if not isinstance(item, dict):
                raise ValueError(f"{source}: not a Kubernetes object: {item!r:.60}")
            objects.append(item)
    return objects


def ref(obj: dict) -> str:
    meta = obj.get("metadata")
    meta = meta if isinstance(meta, dict) else {}
    parts = [obj.get("kind", "?"), meta.get("namespace"), meta.get("name", "?")]
    return "/".join(str(p) for p in parts if p)


def kind_rank(obj: dict) -> int:
    waas = str(obj.get("apiVersion", "")).startswith(GROUP + "/")
    return KIND_ORDER.index(obj["kind"]) if waas and obj.get("kind") in KIND_ORDER else len(KIND_ORDER)


class Dumper(yaml.SafeDumper):
    """Safe dumper writing multi-line strings as literal blocks."""


# kubectl (sigs.k8s.io/yaml) reads these as bool, float and int where YAML 1.1
# does not: resolving them here makes the dumper quote such strings.
Dumper.add_implicit_resolver("tag:yaml.org,2002:bool", re.compile(r"^(?:y|Y|n|N)$"), list("yYnN"))
Dumper.add_implicit_resolver(
    "tag:yaml.org,2002:float",
    re.compile(r"^[-+]?(\.[0-9]+|[0-9]+(\.[0-9]*)?)([eE][-+]?[0-9]+)?$"),
    list("-+.0123456789"),
)
Dumper.add_implicit_resolver("tag:yaml.org,2002:int", re.compile(r"^[-+]?0[oO][0-7_]+$"), list("-+0"))
Dumper.add_representer(
    str,
    lambda d, s: d.represent_scalar("tag:yaml.org,2002:str", s, style="|" if "\n" in s else None),
)


def write_report(results: list[tuple[dict, list[Finding] | None]]) -> Counter:
    counts: Counter = Counter()
    for obj, found in results:
        print(ref(obj), file=sys.stderr)
        if found is None:
            counts["passed"] += 1
            print(f"  passed through unchanged (not a {OLD_API} object)", file=sys.stderr)
            continue
        # A malformed object is written unchanged: not counted as converted.
        counts["malformed" if any(f.path == "malformed" for f in found) else "objects"] += 1
        for f in found:
            counts[f.level] += 1
            print(f"  {f.level:<9} {f.path}: {f.message}", file=sys.stderr)
    print(
        f"\nObjects: {counts['objects']} converted, {counts['malformed']} malformed (written unchanged), "
        f"{counts['passed']} passed through. "
        f"Findings: {counts[MUST_FIX]} must-fix, {counts[CHECK]} check, {counts[CONVERTED]} converted.",
        file=sys.stderr,
    )
    if counts[MUST_FIX]:
        print("Resolve every must-fix item before deleting and re-applying (exit code 2).", file=sys.stderr)
    return counts


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        sys.exit(f"{self.prog}: error: {message}")  # exit code 1


def main(argv: list[str] | None = None) -> int:
    parser = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("inputs", nargs="+", metavar="FILE", help='input file, "-" for stdin')
    parser.add_argument("-o", "--output", metavar="FILE", help="write the converted YAML here (default: stdout)")
    args = parser.parse_args(argv)
    # The raw export is the user's backup: never overwrite an input.
    if args.output and os.path.realpath(args.output) in {os.path.realpath(n) for n in args.inputs if n != "-"}:
        parser.error(f"-o {args.output} is also an input: write the converted YAML to another file")

    try:
        objects = []
        for name in args.inputs:
            if name == "-":
                objects += load_objects(sys.stdin.read(), "<stdin>")
            else:
                with open(name, encoding="utf-8") as f:
                    objects += load_objects(f.read(), name)
    except (OSError, yaml.YAMLError, ValueError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 1

    results = []
    for obj in objects:
        if obj.get("apiVersion") == OLD_API and obj.get("kind") in KIND_ORDER:
            try:
                results.append(convert(obj))
            except Exception as err:  # a malformed field must not abort the other objects
                results.append((obj, [Finding(MUST_FIX, "malformed",
                                              f"cannot convert ({type(err).__name__}: {err}); "
                                              f"written unchanged as {OLD_API}: fix it and convert again")]))
        else:
            results.append((obj, None))
    results.sort(key=lambda r: kind_rank(r[0]))

    text = yaml.dump_all([obj for obj, _ in results], Dumper=Dumper, sort_keys=False, allow_unicode=True)
    try:
        if args.output:
            with open(args.output, "w", encoding="utf-8") as f:
                f.write(text)
        else:
            sys.stdout.write(text)
    except OSError as err:
        print(f"error: {err}", file=sys.stderr)
        return 1

    return 2 if write_report(results)[MUST_FIX] else 0


if __name__ == "__main__":
    sys.exit(main())
