from hukikae.paste import job_dirs
from hukikae.util import write_json


def test_folders_with_commas_and_at_signs_reach_the_paste_whole(tmp_path):
    odd = tmp_path / "Me, Myself@Home/chapters/c00/lipsync"
    spec = tmp_path / "paste_jobs.json"
    write_json(spec, [{"dir": str(odd), "offset": 1440}])
    assert job_dirs(str(spec)) == [(str(odd), 1440)]
    assert job_dirs("work/a@b/lipsync@120,work/c/lipsync") == [("work/a@b/lipsync", 120), ("work/c/lipsync", 0)]


def test_a_face_blurred_in_the_crop_never_comes_back(tmp_path):
    """The crop blurs everyone but the speaker. Someone standing close enough to reach into the pasted ellipse
    must keep the original pixels, while the speaker's face takes the lip-synced crop."""
    import numpy as np

    from hukikae.paste import JobOutput, blend

    speaker, beside = [100, 50, 180, 150], [175, 60, 230, 140]
    job = {"name": "j000_p1", "track": "p1", "f0": 0, "f1": 1, "faces": [{"box": speaker}],
           "crop": [[140.0, 100.0, 200.0]], "ramp_in": False, "ramp_out": False}
    tracks = [{"persons": [{"id": "p1", "face": {"box": speaker}}, {"id": "p2", "face": {"box": beside}}]}]
    out = JobOutput(job, tmp_path / "j000_p1_out.mp4", {"fps": 25.0, "out_fps": 25, "out_size": 512}, 0, 0, tracks)
    out.frame_at = lambda k: np.full((512, 512, 3), 255, np.uint8)  # the lip-synced crop: all white
    img = np.zeros((200, 400, 3), np.uint8)                         # the original frame: all black
    blend(img, out, 0)
    assert img[60:140, 171:234].max() == 0     # the blurred face, as the crop blurred it (box and 4 px around)
    assert img[90:110, 130:150].min() > 250    # the speaker's face is pasted
