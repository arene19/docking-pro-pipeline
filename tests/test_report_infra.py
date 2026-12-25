"""The template and the operator script.

A CloudFormation file is code that nobody runs in a test, which is exactly how
a bucket ends up public eighteen months later. These tests assert the
properties that make the report store safe, so loosening one has to be done on
purpose, in a diff that says so.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

REPO = Path(__file__).resolve().parent.parent
TEMPLATE = REPO / "infra" / "reports" / "template.yaml"
SCRIPT = REPO / "scripts" / "report.py"


class CfnLoader(yaml.SafeLoader):
    """CloudFormation's short tags (``!Ref``, ``!Sub``) are not plain YAML."""


def _tag(loader, suffix, node):
    if isinstance(node, yaml.ScalarNode):
        return {f"Fn::{suffix}": loader.construct_scalar(node)}
    if isinstance(node, yaml.SequenceNode):
        return {f"Fn::{suffix}": loader.construct_sequence(node, deep=True)}
    return {f"Fn::{suffix}": loader.construct_mapping(node, deep=True)}


CfnLoader.add_multi_constructor("!", _tag)


@pytest.fixture(scope="module")
def template() -> dict:
    return yaml.load(TEMPLATE.read_text(encoding="utf-8"), Loader=CfnLoader)


@pytest.fixture(scope="module")
def resources(template) -> dict:
    return template["Resources"]


def test_the_template_parses(template):
    assert template["AWSTemplateFormatVersion"] == "2010-09-09"


def test_the_bucket_blocks_every_kind_of_public_access(resources):
    block = resources["ReportsBucket"]["Properties"]["PublicAccessBlockConfiguration"]
    assert all(block.values()), f"public access is not fully blocked: {block}"


def test_the_bucket_is_encrypted_and_refuses_plain_http(resources):
    encryption = resources["ReportsBucket"]["Properties"]["BucketEncryption"]
    assert encryption["ServerSideEncryptionConfiguration"][0]["ServerSideEncryptionByDefault"]["SSEAlgorithm"]
    policy = resources["ReportsBucketPolicy"]["Properties"]["PolicyDocument"]["Statement"]
    deny = [s for s in policy if s["Effect"] == "Deny" and s["Condition"]["Bool"]["aws:SecureTransport"] == "false"]
    assert deny, "nothing denies unencrypted transport"


def test_reports_expire_and_the_default_matches_the_privacy_text(resources, template):
    """The privacy statement promises a number. This is where it is enforced."""
    rules = resources["ReportsBucket"]["Properties"]["LifecycleConfiguration"]["Rules"]
    retention = [r for r in rules if r["Id"] == "retention"]
    assert retention and retention[0]["Status"] == "Enabled"

    default_days = template["Parameters"]["RetentionDays"]["Default"]
    privacy = (REPO / "src" / "docking_pro" / "legal" / "privacy.md").read_text(encoding="utf-8")
    assert f"**{default_days} days**" in privacy, (
        f"the template keeps reports for {default_days} days by default, "
        "and the privacy statement does not say that number"
    )


def test_versioning_is_not_on_because_a_version_outlives_the_retention_rule(resources):
    assert resources["ReportsBucket"]["Properties"]["VersioningConfiguration"]["Status"] != "Enabled"


def test_the_bucket_survives_deleting_the_stack(resources):
    assert resources["ReportsBucket"]["DeletionPolicy"] == "Retain"


def test_the_function_cannot_read_the_reports_it_writes(resources):
    """A compromise of the endpoint must not become a read of the archive."""
    statements = resources["ReportFunction"]["Properties"]["Policies"][0]["Statement"]
    for statement in statements:
        actions = statement["Action"] if isinstance(statement["Action"], list) else [statement["Action"]]
        for action in actions:
            if action == "s3:GetObject":
                # The one exception: the fixes map the endpoint answers from.
                resource = statement["Resource"]
                assert "index/" in str(resource), f"GetObject is not confined to index/: {resource}"
            assert action not in {"s3:*", "s3:DeleteObject", "s3:ListBucket"}, f"too much: {action}"


def test_the_function_has_a_concurrency_cap(resources):
    """Without one, a customer in a retry loop is an unbounded bill."""
    assert resources["ReportFunction"]["Properties"]["ReservedConcurrentExecutions"] > 0


def test_the_function_url_takes_post_only(resources):
    url = resources["ReportFunction"]["Properties"]["FunctionUrlConfig"]
    assert url["Cors"]["AllowMethods"] == ["POST"]


def test_the_limits_table_expires_its_own_rows(resources):
    ttl = resources["LimitsTable"]["Properties"]["TimeToLiveSpecification"]
    assert ttl["Enabled"] is True
    assert ttl["AttributeName"] == "expires_at"


def test_the_outputs_tell_the_operator_what_to_do_with_them(template):
    outputs = template["Outputs"]
    assert "report_url" in outputs["ReportUrl"]["Description"]
    assert set(outputs) >= {"ReportUrl", "BucketName", "RetentionDays"}


# ----------------------------------------------------------- the script


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], capture_output=True, text=True, timeout=60
    )


def test_the_script_explains_itself(resources):
    result = _run("--help")
    assert result.returncode == 0
    for command in ("list", "show", "reply", "publish-fixes"):
        assert command in result.stdout


def test_every_command_is_reachable():
    for command in ("list", "show", "reply", "publish-fixes"):
        result = _run(command, "--help")
        assert result.returncode == 0, f"{command} --help failed: {result.stderr}"


def test_it_says_which_bucket_it_needs_rather_than_failing_obscurely(monkeypatch):
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "list"],
        capture_output=True,
        text=True,
        timeout=60,
        env={"PATH": "/usr/bin:/bin", "SYSTEMROOT": "C:\\Windows"},
    )
    assert result.returncode != 0
    assert "ARENE_REPORTS_BUCKET" in (result.stderr + result.stdout)


def test_list_offers_the_prioritisation_the_runbook_promises():
    """"Several reports share one code" is the whole prioritisation method,
    so it has to be one flag, not a spreadsheet."""
    result = _run("list", "--help")
    assert "--group-by" in result.stdout


def test_publish_fixes_refuses_something_that_is_not_an_error_code():
    result = _run("--bucket", "b", "publish-fixes", "1.0.6", "E3002", "rm -rf /")
    assert result.returncode != 0
    assert "Not error codes" in (result.stderr + result.stdout)
