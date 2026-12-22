"""The ComfyUI adapter and workflow files, against a stand-in server. No Blender."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from fake_comfyui import FakeComfyUI, png
from modularcharacter.adapters.comfyui.client import (
    ComfyUIClient, ComfyUIError, ComfyUIUnavailable, is_local,
)
from modularcharacter.core.materials.workflow import (
    WorkflowError, fill_workflow, load_workflow, models_used,
)

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "config" / "comfyui" / "inpaint_base_color.example.json"


def test_only_this_machine_is_accepted_unless_allowed() -> None:
    assert is_local("http://127.0.0.1:8188") and is_local("http://localhost:8188")
    assert is_local("http://[::1]:8188")
    assert not is_local("http://192.168.0.10:8188") and not is_local("https://example.com")
    with pytest.raises(ValueError, match="is not this machine"):
        ComfyUIClient("http://192.168.0.10:8188")
    assert ComfyUIClient("http://192.168.0.10:8188", allow_remote=True).url.endswith(":8188")
    with pytest.raises(ValueError, match="Not an http address"):
        ComfyUIClient("file:///tmp/x")


def test_no_server_is_reported_as_unavailable() -> None:
    with FakeComfyUI() as fake:
        url = fake.url
    with pytest.raises(ComfyUIUnavailable, match="No ComfyUI server answered"):
        ComfyUIClient(url, timeout_seconds=2).system_stats()


def test_a_job_is_uploaded_queued_awaited_and_downloaded(tmp_path: Path) -> None:
    source = tmp_path / "in.png"
    source.write_bytes(png(2, 2, (10, 20, 30)))
    with FakeComfyUI(colour=(1, 2, 3)) as fake:
        client = ComfyUIClient(fake.url)
        assert client.system_stats()["system"]["comfyui_version"] == "fake-1"
        name = client.upload_image(source, "asset_00_base_color.png")
        assert name == "asset_00_base_color.png" and fake.uploads[name] == source.read_bytes()
        workflow, _ = load_workflow(EXAMPLE)
        prompt_id = client.queue(fill_workflow(workflow, {
            "{{image}}": name, "{{mask}}": name, "{{prompt}}": "leather",
            "{{negative_prompt}}": "", "{{seed}}": 7}))
        sent = fake.prompts[0]["prompt"]
        assert sent["2"]["inputs"]["image"] == name and sent["7"]["inputs"]["seed"] == 7
        assert sent["4"]["inputs"]["text"] == "leather"
        images = client.output_images(client.wait(prompt_id, poll_seconds=0.01))
        assert len(images) == 1
        target = client.download(images[0], tmp_path / "out" / "generated.png")
        assert target.read_bytes() == png(8, 8, (1, 2, 3))


def test_a_failed_job_raises() -> None:
    with FakeComfyUI(fail_jobs=True) as fake:
        client = ComfyUIClient(fake.url)
        with pytest.raises(ComfyUIError, match="The ComfyUI job failed"):
            client.wait(client.queue({"1": {"class_type": "X", "inputs": {}}}),
                        poll_seconds=0.01)


def test_the_example_workflow_is_usable_and_names_its_model() -> None:
    workflow, sha256 = load_workflow(EXAMPLE)
    assert len(sha256) == 64
    assert models_used(workflow) == [{
        "node": "1", "class_type": "CheckpointLoaderSimple", "input": "ckpt_name",
        "name": "REPLACE_WITH_YOUR_INPAINTING_CHECKPOINT.safetensors"}]
    assert workflow["2"]["inputs"]["image"] == "{{image}}"  # filling does not edit the original
    with pytest.raises(WorkflowError, match="which was not given"):
        fill_workflow(workflow, {"{{image}}": "a", "{{mask}}": "b"})


@pytest.mark.parametrize(("content", "message"), [
    ("not json", "Cannot read workflow"),
    (json.dumps({"nodes": [], "links": []}), "API format"),
    (json.dumps({"1": {"class_type": "LoadImage", "inputs": {"image": "{{image}}"}}}),
     "no input set to {{mask}}"),
])
def test_unusable_workflow_files_are_refused(tmp_path: Path, content: str, message: str) -> None:
    path = tmp_path / "workflow.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(WorkflowError, match=message):
        load_workflow(path)
