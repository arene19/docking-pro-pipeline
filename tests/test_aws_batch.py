"""Tests for AWS Batch cloud hooks."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from docking_pro.batch import queue_runner
from docking_pro.cloud import aws_batch, job_submitter


def test_aws_batch_configured_requires_env(monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_AWS_S3_BUCKET", raising=False)
    monkeypatch.delenv("DOCKING_PRO_AWS_BATCH_QUEUE", raising=False)
    monkeypatch.delenv("DOCKING_PRO_AWS_BATCH_JOB_DEFINITION", raising=False)
    assert aws_batch.aws_batch_configured() is False

    monkeypatch.setenv("DOCKING_PRO_AWS_S3_BUCKET", "bucket")
    monkeypatch.setenv("DOCKING_PRO_AWS_BATCH_QUEUE", "queue")
    monkeypatch.setenv("DOCKING_PRO_AWS_BATCH_JOB_DEFINITION", "jobdef")
    assert aws_batch.aws_batch_configured() is True


def test_submit_aws_batch_job_uploads_and_submits(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_AWS_S3_BUCKET", "test-bucket")
    monkeypatch.setenv("DOCKING_PRO_AWS_BATCH_QUEUE", "test-queue")
    monkeypatch.setenv("DOCKING_PRO_AWS_BATCH_JOB_DEFINITION", "test-jobdef")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")

    job_dir = tmp_path / "batch_job"
    job_dir.mkdir()
    (job_dir / "ligands.csv").write_text("ligand_id,smiles\na,CCO\n", encoding="utf-8")
    (job_dir / "batch_config.yaml").write_text("project_name: test\n", encoding="utf-8")

    mock_s3 = MagicMock()
    mock_batch = MagicMock()
    mock_batch.submit_job.return_value = {"jobId": "aws-123"}

    with patch.object(aws_batch, "_s3_client", return_value=mock_s3), patch.object(
        aws_batch, "_batch_client", return_value=mock_batch
    ):
        result = aws_batch.submit_aws_batch_job(
            job_dir,
            "batch_test",
            receptor_name="VKORC1_Human",
            ligand_count=1,
        )

    assert result["aws_job_id"] == "aws-123"
    assert result["status"] == "submitted"
    assert result["s3_prefix"].startswith("s3://test-bucket/")
    assert mock_s3.upload_file.call_count == 2
    mock_batch.submit_job.assert_called_once()


def test_submit_aws_batch_job_forwards_tier_and_license_env(tmp_path, monkeypatch) -> None:
    """Batch 14: the Batch worker must resolve the same tier as the submitter,
    not whatever is baked into the job definition/AMI, to avoid a silent
    downgrade of docking mode/feature set on the cloud worker.

    10#7: the tier vars still travel, but the license key does not — it was
    readable in plaintext through batch:DescribeJobs, the console and the
    CloudTrail SubmitJob record. The key belongs in the job definition's
    secrets block; see test_resource_cloud_pr22.py for the full behaviour."""
    monkeypatch.setenv("DOCKING_PRO_AWS_S3_BUCKET", "test-bucket")
    monkeypatch.setenv("DOCKING_PRO_AWS_BATCH_QUEUE", "test-queue")
    monkeypatch.setenv("DOCKING_PRO_AWS_BATCH_JOB_DEFINITION", "test-jobdef")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", "test-license-key")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)

    job_dir = tmp_path / "batch_job"
    job_dir.mkdir()
    (job_dir / "ligands.csv").write_text("ligand_id,smiles\na,CCO\n", encoding="utf-8")

    mock_s3 = MagicMock()
    mock_batch = MagicMock()
    mock_batch.submit_job.return_value = {"jobId": "aws-456"}

    with patch.object(aws_batch, "_s3_client", return_value=mock_s3), patch.object(
        aws_batch, "_batch_client", return_value=mock_batch
    ):
        aws_batch.submit_aws_batch_job(
            job_dir,
            "batch_test_tier",
            receptor_name="VKORC1_Human",
            ligand_count=1,
        )

    _, kwargs = mock_batch.submit_job.call_args
    assert "--no-plip" in kwargs["containerOverrides"]["command"]
    env_entries = {e["name"]: e["value"] for e in kwargs["containerOverrides"]["environment"]}
    assert env_entries["DOCKING_PRO_TIER"] == "enterprise"
    assert "DOCKING_PRO_LICENSE_KEY" not in env_entries, "the license key must not travel in plaintext (10#7)"
    assert "test-license-key" not in str(kwargs)
    assert "DOCKING_PRO_LICENSE_SECRET" not in env_entries


def test_poll_aws_missing_job_id_is_failure() -> None:
    status = aws_batch.poll_aws_batch_job("")
    assert status["status"] == "failed"
    assert status["message"] == "Missing AWS Batch job ID"


def test_aws_command_omits_no_plip_when_enabled(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_AWS_S3_BUCKET", "test-bucket")
    monkeypatch.setenv("DOCKING_PRO_AWS_BATCH_QUEUE", "test-queue")
    monkeypatch.setenv("DOCKING_PRO_AWS_BATCH_JOB_DEFINITION", "test-jobdef")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    job_dir = tmp_path / "batch_job"
    job_dir.mkdir()
    (job_dir / "ligands.csv").write_text("ligand_id,smiles\na,CCO\n", encoding="utf-8")
    mock_s3 = MagicMock()
    mock_batch = MagicMock()
    mock_batch.submit_job.return_value = {"jobId": "aws-plip"}
    with patch.object(aws_batch, "_s3_client", return_value=mock_s3), patch.object(
        aws_batch, "_batch_client", return_value=mock_batch
    ):
        aws_batch.submit_aws_batch_job(
            job_dir,
            "batch_plip",
            receptor_name="VKORC1_Human",
            ligand_count=1,
            enable_plip=True,
        )
    _, kwargs = mock_batch.submit_job.call_args
    assert "--no-plip" not in kwargs["containerOverrides"]["command"]


def test_poll_aws_batch_job_completed(monkeypatch) -> None:
    mock_batch = MagicMock()
    mock_batch.describe_jobs.return_value = {"jobs": [{"status": "SUCCEEDED"}]}
    with patch.object(aws_batch, "_batch_client", return_value=mock_batch), patch.object(
        aws_batch, "import_results_from_s3"
    ) as import_mock, patch(
        "docking_pro.cloud.job_submitter.sync_cloud_batch_results",
        return_value=None,
    ):
        status = aws_batch.poll_aws_batch_job(
            "aws-123",
            s3_prefix="s3://test-bucket/docking-pro/batch/job1/",
            station_id="UsageA",
            receptor_name="VKORC1_Human",
        )
    assert status["status"] == "completed"
    assert status["aws_state"] == "SUCCEEDED"
    import_mock.assert_called_once_with("test-bucket", "docking-pro/batch/job1/")


def test_poll_aws_batch_job_failed_cleans_up_s3_when_enabled(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_AWS_CLEANUP_INPUTS", "1")
    mock_batch = MagicMock()
    mock_batch.describe_jobs.return_value = {
        "jobs": [{"status": "FAILED", "statusReason": "OutOfMemory"}]
    }
    mock_s3 = MagicMock()
    mock_s3.get_paginator.return_value.paginate.return_value = [
        {"Contents": [{"Key": "docking-pro/batch/job1/ligands.csv"}]}
    ]
    with patch.object(aws_batch, "_batch_client", return_value=mock_batch), patch.object(
        aws_batch, "_s3_client", return_value=mock_s3
    ):
        status = aws_batch.poll_aws_batch_job(
            "aws-999",
            s3_prefix="s3://test-bucket/docking-pro/batch/job1/",
        )
    assert status["status"] == "failed"
    mock_s3.delete_object.assert_called_once()


def test_poll_aws_batch_job_failed_cleanup_errors_do_not_fail_status(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_AWS_CLEANUP_INPUTS", "1")
    mock_batch = MagicMock()
    mock_batch.describe_jobs.return_value = {"jobs": [{"status": "CANCELLED"}]}
    with patch.object(aws_batch, "_batch_client", return_value=mock_batch), patch.object(
        aws_batch, "_s3_client", side_effect=RuntimeError("boom")
    ):
        status = aws_batch.poll_aws_batch_job(
            "aws-888",
            s3_prefix="s3://test-bucket/docking-pro/batch/job1/",
        )
    assert status["status"] == "failed"
    assert status["aws_state"] == "CANCELLED"


def test_submit_batch_aws_stub_without_config(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_CLOUD_OUT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_AWS_S3_BUCKET", raising=False)

    result = job_submitter.submit_batch(
        {"project_name": "AWS test"},
        {"lig_a": "CCO"},
        backend="aws",
        receptor_name="VKORC1_Human",
        receptor_info={"pdb_id": "6WV3"},
    )
    assert result["backend"] == "aws"
    assert result["status"] == "submitted_stub"
    assert "AWS Batch submission unavailable" in result["message"]


def test_poll_cloud_job_routes_backend() -> None:
    with patch.object(job_submitter, "poll_aws_batch_job", return_value={"status": "running"}) as aws_poll:
        status = job_submitter.poll_cloud_job(
            {
                "backend": "aws",
                "aws_job_id": "abc",
                "s3_prefix": "s3://b/p/",
                "station_id": "S1",
                "receptor_name": "R1",
                "job_dir": "/jobs/1",
            }
        )
    assert status["status"] == "running"
    aws_poll.assert_called_once_with(
        "abc",
        s3_prefix="s3://b/p/",
        station_id="S1",
        receptor_name="R1",
        job_dir="/jobs/1",
    )

    with patch.object(job_submitter, "poll_slurm_job", return_value={"status": "running"}) as slurm_poll:
        status = job_submitter.poll_cloud_job(
            {
                "backend": "slurm",
                "slurm_id": "99",
                "station_id": "S2",
                "receptor_name": "R2",
            }
        )
    assert status["status"] == "running"
    slurm_poll.assert_called_once_with(
        "99",
        station_id="S2",
        receptor_name="R2",
        job_dir=None,
    )


# --- 10#4: a prefix that holds no results must not be imported as success -----------


def _fake_s3(objects: dict[str, str]) -> MagicMock:
    """An S3 client whose bucket holds ``objects`` (key -> file text)."""
    s3 = MagicMock()
    paginator = MagicMock()
    paginator.paginate.return_value = [{"Contents": [{"Key": key} for key in objects]}]
    s3.get_paginator.return_value = paginator

    def _download(_bucket: str, key: str, filename: str) -> None:
        Path(filename).write_text(objects[key], encoding="utf-8")

    s3.download_file.side_effect = _download
    return s3


def test_import_results_from_s3_rejects_prefix_without_results(tmp_station) -> None:
    """Only the staged inputs are under the prefix (nothing uploaded results).

    The station already has an older batch_results.csv; it used to satisfy the
    post-download existence check and be reported as this job's result.
    """
    from docking_pro.paths import rel

    stale = rel("results", "batch_results.csv")
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_text("ligand_id\nOLD\n", encoding="utf-8")
    s3 = _fake_s3(
        {
            "docking-pro/batch/job1/ligands.csv": "ligand_id,smiles\nA,CC\n",
            "docking-pro/batch/job1/batch_config.yaml": "receptor_info: {}\n",
        }
    )
    with patch.object(aws_batch, "_s3_client", return_value=s3):
        with pytest.raises(FileNotFoundError, match="batch_results.csv"):
            aws_batch.import_results_from_s3("test-bucket", "docking-pro/batch/job1/")
    assert stale.read_text(encoding="utf-8") == "ligand_id\nOLD\n"
    assert not rel("results", "ligands.csv").exists(), "a failed import must not touch results/"


def test_import_results_from_s3_returns_the_downloaded_results(tmp_station) -> None:
    from docking_pro.paths import rel

    stale = rel("results", "batch_results.csv")
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_text("ligand_id\nOLD\n", encoding="utf-8")
    s3 = _fake_s3(
        {
            "docking-pro/batch/job1/ligands.csv": "ligand_id,smiles\nA,CC\n",
            "docking-pro/batch/job1/batch_results.csv": "ligand_id\nNEW\n",
        }
    )
    with patch.object(aws_batch, "_s3_client", return_value=s3):
        path = aws_batch.import_results_from_s3("test-bucket", "docking-pro/batch/job1/")
    assert path == stale
    assert path.read_text(encoding="utf-8") == "ligand_id\nNEW\n"


def test_poll_aws_batch_job_succeeded_without_uploaded_results_is_failed(tmp_station) -> None:
    """A SUCCEEDED job whose results never reached S3 is not "completed" on stale data."""
    from docking_pro.paths import rel

    stale = rel("results", "batch_results.csv")
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_text("ligand_id\nOLD\n", encoding="utf-8")
    mock_batch = MagicMock()
    mock_batch.describe_jobs.return_value = {"jobs": [{"status": "SUCCEEDED"}]}
    s3 = _fake_s3({"docking-pro/batch/job1/ligands.csv": "ligand_id,smiles\nA,CC\n"})
    with patch.object(aws_batch, "_batch_client", return_value=mock_batch), patch.object(
        aws_batch, "_s3_client", return_value=s3
    ):
        status = aws_batch.poll_aws_batch_job(
            "aws-123",
            s3_prefix="s3://test-bucket/docking-pro/batch/job1/",
            receptor_name="VKORC1_Human",
        )
    assert status["status"] == "failed"
    assert "results_path" not in status
    assert "batch_results.csv" in status["message"]


# --- 10#4: the worker uploads its own results, fail-safe -----------------------------
#
# No pytestmark, no skipif and no importorskip in this module, and nothing here
# imports fcntl at module scope, so every case below runs in both the plain and
# the stubbed suite rather than skipping into a clean-looking blank.
#
# botocore is NOT installed on the machine these tests run on, so the AWS
# exceptions are stubbed. The stubs reproduce the two things the production code
# actually keys on: the ``response`` mapping botocore's ClientError carries
# (``Error.Code`` and ``ResponseMetadata.HTTPStatusCode``) and the defining
# module, since boto3 and botocore are what ``_raised_by_aws_sdk`` looks for.


class _StubClientError(Exception):
    """Shaped like botocore.exceptions.ClientError."""

    def __init__(self, code: str, status: int | None = 403, operation: str = "PutObject") -> None:
        self.response: dict = {"Error": {"Code": code, "Message": "stub"}}
        if status is not None:
            self.response["ResponseMetadata"] = {"HTTPStatusCode": status}
        super().__init__(f"An error occurred ({code}) when calling the {operation} operation: stub")


class _StubBotoCoreError(Exception):
    """Shaped like a botocore.exceptions.BotoCoreError subclass: no ``response``."""


class _StubS3UploadFailedError(Exception):
    """Shaped like boto3.exceptions.S3UploadFailedError."""


_StubClientError.__module__ = "botocore.exceptions"
_StubBotoCoreError.__module__ = "botocore.exceptions"
_StubS3UploadFailedError.__module__ = "boto3.exceptions"


def _raise_wrapped_like_boto3(code: str) -> None:
    """Raise the way boto3's S3Transfer.upload_file does.

    It catches botocore's ClientError and raises S3UploadFailedError with the
    client error only interpolated into the message and no ``from``, so the
    structured error survives on ``__context__`` and nowhere else.
    """
    try:
        raise _StubClientError(code)
    except _StubClientError as exc:
        raise _StubS3UploadFailedError(f"Failed to upload a to b/c: {exc}")


def _write_worker_results(results_dir: Path, receptor: str = "REC") -> None:
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / "batch_results.csv").write_text("ligand_id\nNEW\n", encoding="utf-8")
    poses = results_dir / "docked_poses" / receptor
    poses.mkdir(parents=True, exist_ok=True)
    (poses / "lig1_docked.pdbqt").write_text("MODEL 1\nENDMDL\n", encoding="utf-8")


def test_upload_results_to_s3_writes_to_the_prefix_the_importer_reads(tmp_path) -> None:
    _write_worker_results(tmp_path)
    s3 = MagicMock()
    with patch.object(aws_batch, "_s3_client", return_value=s3):
        keys = aws_batch.upload_results_to_s3("s3://test-bucket/docking-pro/batch/job1/", tmp_path, "REC")
    assert sorted(keys) == [
        "docking-pro/batch/job1/batch_results.csv",
        "docking-pro/batch/job1/docked_poses/REC/lig1_docked.pdbqt",
    ]
    for call in s3.upload_file.call_args_list:
        assert call.args[1] == "test-bucket"


def test_upload_results_to_s3_without_results_csv_fails(tmp_path) -> None:
    with patch.object(aws_batch, "_s3_client", return_value=MagicMock()):
        with pytest.raises(aws_batch.ResultsUploadError, match="batch_results.csv"):
            aws_batch.upload_results_to_s3("s3://test-bucket/p/", tmp_path, "REC")


def _upload_raising(tmp_path, error: BaseException | Callable[[], None]):
    _write_worker_results(tmp_path)
    s3 = MagicMock()
    s3.upload_file.side_effect = error
    with patch.object(aws_batch, "_s3_client", return_value=s3):
        with pytest.raises(aws_batch.ResultsUploadError) as err:
            aws_batch.upload_results_to_s3("s3://test-bucket/docking-pro/batch/job1/", tmp_path, "REC")
    return err.value


def test_denied_put_object_is_classified_as_a_refusal_and_names_the_permission(tmp_path) -> None:
    exc = _upload_raising(tmp_path, _StubClientError("AccessDenied"))
    assert exc.refused is True
    message = str(exc)
    assert "test-bucket" in message and "docking-pro/batch/job1" in message
    assert "s3:PutObject" in message and "AccessDenied" in message


def test_a_refusal_wrapped_by_boto3_upload_file_is_still_a_refusal(tmp_path) -> None:
    """boto3 converts ClientError into S3UploadFailedError without ``from``.

    The error code then lives only on ``__context__``. A classifier that looked
    at the raised exception alone would read this as an unexplained failure and,
    under DOCKING_PRO_REQUIRE_RESULTS_UPLOAD, fail the job for a missing
    permission it was supposed to report.
    """
    exc = _upload_raising(tmp_path, lambda *_a, **_k: _raise_wrapped_like_boto3("AccessDenied"))
    assert exc.refused is True
    assert "s3:PutObject" in str(exc)


def test_a_403_with_an_unlisted_code_is_still_a_refusal(tmp_path) -> None:
    """The HTTP status decides, so a code this module has never heard of counts."""
    exc = _upload_raising(tmp_path, _StubClientError("SomeFutureDenialCode", status=403))
    assert exc.refused is True
    assert "SomeFutureDenialCode" in str(exc)


def test_a_known_403_code_with_no_status_metadata_is_still_a_refusal(tmp_path) -> None:
    exc = _upload_raising(tmp_path, _StubClientError("SignatureDoesNotMatch", status=None))
    assert exc.refused is True


def test_a_kms_access_denied_is_a_refusal(tmp_path) -> None:
    """A bucket with SSE-KMS default encryption refuses PutObject through KMS."""
    exc = _upload_raising(tmp_path, _StubClientError("KMS.AccessDeniedException", status=None))
    assert exc.refused is True
    assert "kms:GenerateDataKey" in str(exc)


def test_a_non_403_aws_error_fails_the_upload_but_is_not_a_refusal(tmp_path) -> None:
    exc = _upload_raising(tmp_path, _StubClientError("NoSuchBucket", status=404))
    assert exc.refused is False
    assert "test-bucket" in str(exc)


def test_an_aws_error_with_no_response_payload_is_not_a_refusal(tmp_path) -> None:
    exc = _upload_raising(tmp_path, _StubBotoCoreError("Could not connect to the endpoint URL"))
    assert exc.refused is False
    assert "Could not connect" in str(exc)


def test_a_bug_in_our_own_code_is_not_reported_as_an_upload_problem(tmp_path) -> None:
    """The fail-safe must not become a blanket except that hides our own bugs."""
    _write_worker_results(tmp_path)
    s3 = MagicMock()
    s3.upload_file.side_effect = TypeError("upload_file() got an unexpected keyword argument")
    with patch.object(aws_batch, "_s3_client", return_value=s3):
        with pytest.raises(TypeError):
            aws_batch.upload_results_to_s3("s3://test-bucket/docking-pro/batch/job1/", tmp_path, "REC")


def test_results_upload_required_is_off_unless_set(monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_REQUIRE_RESULTS_UPLOAD", raising=False)
    assert aws_batch.results_upload_required() is False
    monkeypatch.setenv("DOCKING_PRO_REQUIRE_RESULTS_UPLOAD", "0")
    assert aws_batch.results_upload_required() is False
    for value in ("1", "true", "YES"):
        monkeypatch.setenv("DOCKING_PRO_REQUIRE_RESULTS_UPLOAD", value)
        assert aws_batch.results_upload_required() is True


def _run_worker_main(s3: MagicMock, run_exit_code: int = 0) -> int:
    """Run queue_runner.main() as the Batch container does, with the run itself stubbed."""
    from docking_pro.paths import rel

    def fake_download(_prefix: str, dest: Path) -> None:
        (dest / "batch_config.yaml").write_text("receptor_info: {}\n", encoding="utf-8")
        (dest / "ligands.csv").write_text("ligand_id,smiles\nA,CC\n", encoding="utf-8")

    def fake_run(*_args, **_kwargs) -> int:
        if run_exit_code == 0:
            _write_worker_results(rel("results"))
        return run_exit_code

    with patch.object(aws_batch, "download_s3_prefix", fake_download), patch.object(
        queue_runner, "_run_from_paths", fake_run
    ), patch.object(aws_batch, "_s3_client", return_value=s3):
        return queue_runner.main(
            ["--s3-input-prefix", "s3://test-bucket/docking-pro/batch/job1/", "--receptor-name", "REC"]
        )


def test_worker_uploads_results_after_a_successful_run(tmp_station) -> None:
    s3 = MagicMock()
    assert _run_worker_main(s3) == 0
    keys = {call.args[2] for call in s3.upload_file.call_args_list}
    assert "docking-pro/batch/job1/batch_results.csv" in keys


def test_worker_still_succeeds_when_the_job_role_cannot_put_objects(tmp_station, caplog, monkeypatch) -> None:
    """THE POINT OF THIS CHANGE.

    A Batch job role without s3:PutObject must leave the job exactly where it
    was before the worker uploaded anything - finished, with its own exit code -
    not failing at the very end. Anything else is strictly worse than not
    uploading at all.
    """
    monkeypatch.delenv("DOCKING_PRO_REQUIRE_RESULTS_UPLOAD", raising=False)
    s3 = MagicMock()
    s3.upload_file.side_effect = _StubClientError("AccessDenied")
    with caplog.at_level(logging.ERROR):
        assert _run_worker_main(s3) == 0
    logged = caplog.text
    assert "test-bucket" in logged
    assert "docking-pro/batch/job1" in logged
    assert "s3:PutObject" in logged
    assert "DOCKING_PRO_REQUIRE_RESULTS_UPLOAD" in logged


def test_worker_fails_the_job_on_a_failed_upload_only_when_the_site_opts_in(
    tmp_station, monkeypatch
) -> None:
    monkeypatch.setenv("DOCKING_PRO_REQUIRE_RESULTS_UPLOAD", "1")
    s3 = MagicMock()
    s3.upload_file.side_effect = _StubClientError("AccessDenied")
    assert _run_worker_main(s3) == 1


def test_worker_does_not_upload_when_the_run_itself_failed(tmp_station) -> None:
    s3 = MagicMock()
    assert _run_worker_main(s3, run_exit_code=2) == 2
    assert s3.upload_file.call_args_list == []
