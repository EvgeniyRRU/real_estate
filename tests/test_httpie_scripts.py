from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_general_purpose_httpie_scripts_require_explicit_resource_arguments() -> None:
    expected_required_arguments = {
        "docs/httpie/api/v1/upload/upload_image.sh": "IMAGE_FILE",
        "docs/httpie/api/v1/image_processing/create_processing_job.sh": "UPLOAD_ID",
        "docs/httpie/api/v1/image_processing/list_processing_jobs.sh": "UPLOAD_ID",
        "docs/httpie/api/v1/image_processing/read_processing_job.sh": "JOB_ID",
    }

    for relative_path, argument_name in expected_required_arguments.items():
        script = (PROJECT_ROOT / relative_path).read_text(encoding="utf-8")

        assert f'${{1:?Usage:' in script
        assert f"{argument_name}=" in script
