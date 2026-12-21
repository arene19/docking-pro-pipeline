"""Tests for AWS Batch cloud hooks."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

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
    downgrade of docking mode/feature set on the cloud worker."""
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
    assert env_entries["DOCKING_PRO_LICENSE_KEY"] == "test-license-key"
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


# --- 10#4: the worker uploads its own results ---------------------------------------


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


def test_upload_results_to_s3_names_bucket_prefix_and_permission_on_failure(tmp_path) -> None:
    _write_worker_results(tmp_path)
    s3 = MagicMock()
    s3.upload_file.side_effect = RuntimeError("AccessDenied")
    with patch.object(aws_batch, "_s3_client", return_value=s3):
        with pytest.raises(aws_batch.ResultsUploadError) as err:
            aws_batch.upload_results_to_s3("s3://test-bucket/docking-pro/batch/job1/", tmp_path, "REC")
    message = str(err.value)
    assert "test-bucket" in message and "docking-pro/batch/job1" in message
    assert "s3:PutObject" in message and "AccessDenied" in message


def test_upload_results_to_s3_without_results_csv_fails(tmp_path) -> None:
    with patch.object(aws_batch, "_s3_client", return_value=MagicMock()):
        with pytest.raises(aws_batch.ResultsUploadError, match="batch_results.csv"):
            aws_batch.upload_results_to_s3("s3://test-bucket/p/", tmp_path, "REC")


def _run_worker_main(tmp_station, s3: MagicMock) -> int:
    """Run queue_runner.main() as the Batch container does, with the run itself stubbed."""
    from docking_pro.batch import queue_runner
    from docking_pro.paths import rel

    def fake_download(_prefix: str, dest: Path) -> None:
        (dest / "batch_config.yaml").write_text("receptor_info: {}\n", encoding="utf-8")
        (dest / "ligands.csv").write_text("ligand_id,smiles\nA,CC\n", encoding="utf-8")

    def fake_run(*_args, **_kwargs) -> int:
        _write_worker_results(rel("results"))
        return 0

    with patch.object(aws_batch, "download_s3_prefix", fake_download), patch.object(
        queue_runner, "_run_from_paths", fake_run
    ), patch.object(aws_batch, "_s3_client", return_value=s3):
        return queue_runner.main(
            ["--s3-input-prefix", "s3://test-bucket/docking-pro/batch/job1/", "--receptor-name", "REC"]
        )


def test_worker_uploads_results_after_a_successful_run(tmp_station) -> None:
    s3 = MagicMock()
    assert _run_worker_main(tmp_station, s3) == 0
    keys = {call.args[2] for call in s3.upload_file.call_args_list}
    assert "docking-pro/batch/job1/batch_results.csv" in keys


def test_worker_fails_the_job_when_the_upload_fails(tmp_station) -> None:
    """A SUCCEEDED job with nothing on S3 is the bug; a failed upload must fail the job."""
    s3 = MagicMock()
    s3.upload_file.side_effect = RuntimeError("AccessDenied")
    assert _run_worker_main(tmp_station, s3) == 1
