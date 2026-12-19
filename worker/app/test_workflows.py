import unittest

from app.workflows import REALISM_LORA_STRENGTH, frames_for, motion_prompt, prepare


class WorkflowTests(unittest.TestCase):
    def test_z_image_turbo_workflow(self) -> None:
        job = {
            "model": "z-image-turbo",
            "prompt": "sunny cafe in Tokyo",
            "width": 1024,
            "height": 1024,
            "seed": 42,
        }
        graph = prepare(job)
        self.assertEqual(graph["4"]["inputs"]["text"], "sunny cafe in Tokyo")
        self.assertEqual(graph["8"]["inputs"]["steps"], 8)
        self.assertEqual(graph["8"]["inputs"]["cfg"], 1.0)
        self.assertEqual(graph["8"]["inputs"]["sampler_name"], "res_multistep")
        self.assertEqual(graph["8"]["inputs"]["negative"], ["5", 0])

    def test_templates_link_to_real_nodes(self) -> None:
        job = {
            "model": "wai-illustrious",
            "prompt": "雨",
            "negativePrompt": "blur",
            "width": 832,
            "height": 1216,
            "steps": 28,
            "seed": 4,
            "lora": "coat.safetensors",
            "loraStrength": 0.7,
        }
        graph = prepare(job)
        self.assertEqual(graph["3"]["inputs"]["text"], "雨")
        self.assertEqual(graph["6"]["inputs"]["model"], ["2", 0])

        photo = prepare({**job, "model": "chroma1-hd", "lora": "", "steps": None})
        self.assertEqual(photo["9"]["inputs"]["seed"], 4)
        self.assertEqual(photo["9"]["inputs"]["steps"], 36)
        self.assertEqual(photo["13"]["inputs"]["strength_model"], REALISM_LORA_STRENGTH)
        self.assertEqual(REALISM_LORA_STRENGTH, 1.0)
        self.assertNotIn("12", photo)

    def test_video_segment_prompt_and_frame_count(self) -> None:
        self.assertEqual(frames_for("wan22-5b", 5), (121, 24))
        self.assertEqual(frames_for("wan22-14b", 5), (81, 16))
        job = {
            "model": "wan22-5b",
            "prompt": "wind",
            "negativePrompt": "",
            "width": 1280,
            "height": 704,
            "seed": 9,
            "segmentIndex": 2,
            "segmentSeconds": 5,
        }
        self.assertIn("seamless continuation", motion_prompt(job))
        graph = prepare(job, "frame.png")
        self.assertEqual(graph["1"]["inputs"]["unet_name"], "Wan2_2-TI2V-5B_fp8_e4m3fn_scaled_KJ.safetensors")
        self.assertEqual(graph["2"]["inputs"]["clip_name"], "umt5_xxl_fp8_e4m3fn_scaled.safetensors")
        self.assertEqual(graph["7"]["inputs"]["image"], "frame.png")
        self.assertEqual(graph["8"]["inputs"]["length"], 121)
        self.assertEqual(graph["9"]["inputs"]["seed"], 9)

        rich = prepare(
            {**job, "model": "wan22-14b", "segmentIndex": 1, "lora": "style.safetensors"},
            "frame.png",
        )
        self.assertEqual(rich["14"]["inputs"]["length"], 81)
        self.assertEqual(rich["3"]["inputs"]["model"], ["30", 0])
        self.assertEqual(rich["20"]["inputs"]["width"], 1280)


if __name__ == "__main__":
    unittest.main()
