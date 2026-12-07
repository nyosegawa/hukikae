import argparse

import pytest

from hukikae import cli
from hukikae.pipeline import Options, save_project
from hukikae.util import StepError, write_json


@pytest.fixture
def started(tmp_path):
    """A work directory started from a.mp4, English into French, on Modal with 2 GPUs."""
    (tmp_path / "a.mp4").touch()
    (tmp_path / "b.mp4").touch()
    save_project(tmp_path / "wd", tmp_path / "a.mp4", Options(source="en", target="fr", remote=True, gpus=2))
    write_json(tmp_path / "wd/languages.json", {"source": "en", "target": "fr-FR"})
    return tmp_path


def dub_args(root, **given):
    args = {"input": root / "a.mp4", "work_dir": root / "wd",
            **dict.fromkeys(("source", "target", "chapter_sec", "remote", "no_lipsync", "yaw_max", "gpus",
                             "bandit_python", "bandit_repo", "bandit_ckpt"))}
    return argparse.Namespace(**{**args, **given})


def test_dub_again_keeps_the_options_a_work_directory_was_started_with(started):
    opts = cli.dub_options(dub_args(started))
    assert (opts.target, opts.remote, opts.gpus) == ("fr", True, 2)
    assert cli.dub_options(dub_args(started, gpus=8)).gpus == 8


@pytest.mark.parametrize("given", [{"input": "b.mp4"}, {"target": "ja"}, {"source": "de"}])
def test_dub_refuses_another_input_or_other_languages_for_a_started_directory(started, given):
    if "input" in given:
        given = {"input": started / given["input"]}
    with pytest.raises(StepError):
        cli.dub_options(dub_args(started, **given))


def test_a_time_just_under_a_minute_is_written_as_the_next_minute():
    assert cli.clock(59.96) == "1:00.0"


def test_the_macos_wheel_that_says_x86_64_only_is_said_to_be_universal2():
    """mediapipe 0.10.21's universal2 wheel says x86_64 in its WHEEL file, and uv installs it again on every run on
    Apple silicon until it says universal2."""
    wheel = "Wheel-Version: 1.0\nRoot-Is-Purelib: false\nTag: cp312-cp312-macosx_14_0_x86_64\nGenerator: delocate\n"
    assert "Tag: cp312-cp312-macosx_11_0_universal2\n" in cli.universal_tags(wheel)
    linux = "Tag: cp312-cp312-manylinux_2_28_x86_64\n"
    assert cli.universal_tags(linux) == linux


def test_cost_of_a_directory_gemini_was_never_asked_for_is_nothing(tmp_path, capsys):
    cli.run(argparse.Namespace(command="cost", work_dir=tmp_path))
    assert "$0.00" in capsys.readouterr().out
