"""Regression coverage for mobile container, stream and orientation metadata."""

import unittest

from backend.local.video.compatibility import Presentation, presentation
from backend.local.video.screen import video_filter


class MobilePlaybackTests(unittest.TestCase):
    def plan(self, name="clip.mp4", audio="aac", **details):
        stream = {"codec_type": "video", "codec_name": "h264", "pix_fmt": "yuv420p", "width": 1920, "height": 1080}
        cover = {"codec_type": "video", "disposition": {"attached_pic": 1}}
        streams = [cover, {**stream, **details}]
        if audio:
            streams.insert(0, {"codec_type": "audio", "codec_name": audio})
        return presentation(name, {"streams": streams, "format": {"duration": "12.25"}})

    def test_direct_playback(self):
        self.assertIsNone(self.plan())
        self.assertIsNone(self.plan("clip.M4V", audio=None))
        self.assertIsNone(self.plan("clip.mkv", codec_name="hevc"))
        self.assertIsNone(presentation("clip.mp4", {"streams": [{"codec_type": "audio"}]}))

    def test_camera_and_downloaded_video(self):
        for plan in (
            self.plan("clip.MOV"),
            self.plan(codec_name="hevc"),
            self.plan(audio="opus"),
            self.plan(pix_fmt="yuv420p10le"),
            self.plan(tags={"rotate": "-90"}),
            self.plan(side_data_list=[{"rotation": 180}]),
            self.plan(width=1080, height=1920),
        ):
            self.assertEqual(plan, Presentation(12.25))

    def test_hdr_mapping_only_for_recognized_metadata(self):
        for transfer in ("smpte2084", "arib-std-b67"):
            plan = self.plan(codec_name="hevc", color_transfer=transfer)
            self.assertEqual(plan, Presentation(12.25, transfer))
            self.assertIn("tonemap=", video_filter(plan))
            self.assertIn("t=bt709", video_filter(plan))
        self.assertIsNone(self.plan(color_transfer="bt709"))
        self.assertNotIn("tonemap=", video_filter(self.plan("clip.mov", color_transfer="unknown")))
