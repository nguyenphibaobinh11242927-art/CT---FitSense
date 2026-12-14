"""SCRUM-17: fast deterministic tests, no Streamlit or network required."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from src.exercise_library import (CATALOG_PATH, EQUIPMENT, MUSCLES, load_catalog,
                                  normalize, search_exercises, suggest_alternatives,
                                  validate_catalog)


class TestExerciseLibrary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = load_catalog()

    def test_catalog_size_and_unique_ids(self):
        self.assertGreaterEqual(len(self.catalog), 15)
        self.assertEqual(len({x['id'] for x in self.catalog}), len(self.catalog))

    def test_original_fixture_persists(self):
        self.assertTrue({'squat','push_up','plank','glute_bridge','bench_dip'} <= {x['id'] for x in self.catalog})

    def test_search_vietnamese_accent_insensitive(self):
        self.assertIn('push_up', {x['id'] for x in search_exercises(self.catalog, 'hit dat')})

    def test_search_english_name(self):
        self.assertIn('squat', {x['id'] for x in search_exercises(self.catalog, 'Bodyweight Squat')})

    def test_search_muscle_name(self):
        self.assertIn('push_up', {x['id'] for x in search_exercises(self.catalog, 'nguc')})

    def test_primary_vs_secondary(self):
        self.assertIn('push_up', {x['id'] for x in search_exercises(self.catalog,muscle='chest',role='primary')})
        self.assertNotIn('push_up', {x['id'] for x in search_exercises(self.catalog,muscle='chest',role='secondary')})

    def test_equipment_filter(self):
        chosen=search_exercises(self.catalog,equipment='chair')
        self.assertTrue(chosen)
        self.assertTrue(all('chair' in x['equipment'] for x in chosen))

    def test_difficulty_filter(self):
        self.assertTrue(all(x['difficulty']=='Beginner' for x in search_exercises(self.catalog,difficulty='Beginner')))

    def test_category_filter(self):
        self.assertTrue(all(x['category']=='Cardio' for x in search_exercises(self.catalog,category='Cardio')))

    def test_combination_filter(self):
        found=search_exercises(self.catalog,query='chest',difficulty='Intermediate')
        self.assertTrue(all(x['difficulty']=='Intermediate' for x in found))

    def test_no_matches(self):
        self.assertEqual(search_exercises(self.catalog,'nonexistent-movement-name'),[])

    def test_invalid_role(self):
        with self.assertRaises(ValueError): search_exercises(self.catalog,role='typo')

    def test_alternatives_explicit_only(self):
        ex=next(x for x in self.catalog if x['id']=='push_up')
        self.assertEqual({x['id'] for x in suggest_alternatives(ex,self.catalog)},set(ex['alternatives']))

    def test_alternatives_filtered_by_equipment(self):
        ex=next(x for x in self.catalog if x['id']=='push_up')
        self.assertEqual([x['id'] for x in suggest_alternatives(ex,self.catalog,available_equipment=set())],['wall_push_up'])

    def test_alternatives_filtered_by_injury(self):
        ex=next(x for x in self.catalog if x['id']=='push_up')
        self.assertEqual(suggest_alternatives(ex,self.catalog,limitations={'wrist'}),[])

    def test_bad_duplicate_id(self):
        data=copy.deepcopy(self.catalog);data.append(copy.deepcopy(data[0]))
        with self.assertRaises(ValueError): validate_catalog(data)

    def test_unknown_alternative(self):
        data=copy.deepcopy(self.catalog);data[0]['alternatives']=['missing']
        with self.assertRaises(ValueError): validate_catalog(data)

    def test_missing_safety(self):
        data=copy.deepcopy(self.catalog);data[0]['safety_notes']=''
        with self.assertRaises(ValueError): validate_catalog(data)

    def test_unknown_equipment(self):
        data=copy.deepcopy(self.catalog);data[0]['equipment']=['treadmill']
        with self.assertRaises(ValueError): validate_catalog(data)

    def test_schema_version(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/'db.json';f.write_text(json.dumps({'schema_version':2,'exercises':self.catalog}),encoding='utf-8')
            with self.assertRaises(ValueError): load_catalog(f)

    def test_media_gifs_exist(self):
        for ex in self.catalog:
            gif_rel = ex.get('media_gif')
            self.assertTrue(gif_rel, f"Missing media_gif for {ex['id']}")
            gif_path = CATALOG_PATH.parents[1] / gif_rel
            self.assertTrue(gif_path.is_file(), f"GIF file not found: {gif_path}")
            header = gif_path.read_bytes()[:6]
            self.assertIn(header, (b'GIF89a', b'GIF87a'), f"Invalid GIF header for {gif_rel}")

    def test_fixed_exercise_gif_limb_lengths_remain_constant(self):
        import math
        import sys
        from PIL import Image, ImageDraw

        scripts_dir = str(CATALOG_PATH.parents[1] / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import generate_exercise_gifs as gen

        orig_draw_side = gen.draw_side_figure
        recorded = {}
        try:
            def capture_side(draw, **kw):
                def d(a, b):
                    return math.hypot(a[0] - b[0], a[1] - b[1])
                recorded.setdefault(current_id, []).append({
                    "torso": d(kw["hip"], kw["shoulder"]),
                    "near_thigh": d(kw["hip"], kw["near_knee"]),
                    "near_shin": d(kw["near_knee"], kw["near_ankle"]),
                    "near_uarm": d(kw["shoulder"], kw["near_elbow"]),
                    "near_farm": d(kw["near_elbow"], kw["near_wrist"]),
                })

            gen.draw_side_figure = capture_side
            img = Image.new("RGB", (gen.W2, gen.H2))
            dr = ImageDraw.Draw(img)
            for current_id in ("knee_push_up", "wall_push_up", "hamstring_walkout"):
                for frame_idx in range(gen.N_FRAMES):
                    gen.POSE_DISPATCH[current_id](dr, frame_idx, set())
        finally:
            gen.draw_side_figure = orig_draw_side

        for ex_id in ("knee_push_up", "wall_push_up", "hamstring_walkout"):
            gif_path = CATALOG_PATH.parents[1] / "assets" / "exercises" / f"{ex_id}.gif"
            with Image.open(gif_path) as im:
                self.assertEqual(im.n_frames, gen.N_FRAMES)
            samples = recorded[ex_id]
            self.assertEqual(len(samples), gen.N_FRAMES)
            for seg in ("torso", "near_thigh", "near_shin", "near_uarm", "near_farm"):
                vals = [s[seg] for s in samples]
                self.assertLess(max(vals) - min(vals), 1.0, f"{ex_id} {seg} drifted: {vals}")

    def test_standing_w_raise_gif_is_symmetric_and_forms_w(self):
        import math
        import sys
        from PIL import Image, ImageDraw

        scripts_dir = str(CATALOG_PATH.parents[1] / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import generate_exercise_gifs as gen

        gif_path = CATALOG_PATH.parents[1] / "assets" / "exercises" / "standing_w_raise.gif"
        with Image.open(gif_path) as im:
            self.assertEqual(im.n_frames, gen.N_FRAMES)

        orig_draw_front = gen.draw_front_figure
        frames = []
        try:
            def capture_front(draw, **kw):
                frames.append(kw)

            gen.draw_front_figure = capture_front
            img = Image.new("RGB", (gen.W2, gen.H2))
            dr = ImageDraw.Draw(img)
            for frame_idx in range(gen.N_FRAMES):
                gen.POSE_DISPATCH["standing_w_raise"](dr, frame_idx, set())
        finally:
            gen.draw_front_figure = orig_draw_front

        self.assertEqual(len(frames), gen.N_FRAMES)
        uarm_lens = []
        farm_lens = []
        for idx, kw in enumerate(frames):
            le, re = kw["left_elbow"], kw["right_elbow"]
            lw, rw = kw["left_wrist"], kw["right_wrist"]
            ls, rs = kw["left_shoulder"], kw["right_shoulder"]
            self.assertLess(abs((le[0] + re[0]) - gen.W2), 0.5, f"frame {idx} elbow X asymmetric")
            self.assertLess(abs(le[1] - re[1]), 0.5, f"frame {idx} elbow Y asymmetric")
            self.assertLess(abs((lw[0] + rw[0]) - gen.W2), 0.5, f"frame {idx} wrist X asymmetric")
            self.assertLess(abs(lw[1] - rw[1]), 0.5, f"frame {idx} wrist Y asymmetric")
            self.assertLess(lw[0], ls[0], f"frame {idx} left wrist crossed shoulder")
            self.assertGreater(rw[0], rs[0], f"frame {idx} right wrist crossed shoulder")
            uarm_lens.append(math.hypot(re[0] - rs[0], re[1] - rs[1]))
            farm_lens.append(math.hypot(rw[0] - re[0], rw[1] - re[1]))

        self.assertLess(max(uarm_lens) - min(uarm_lens), 1.0)
        self.assertLess(max(farm_lens) - min(farm_lens), 1.0)

        peak = frames[gen.N_FRAMES // 2]
        self.assertGreater(peak["right_elbow"][1], peak["right_shoulder"][1] + 20)
        self.assertGreater(peak["right_elbow"][0], peak["right_shoulder"][0] + 35)
        self.assertLess(peak["right_wrist"][1], peak["right_elbow"][1] - 35)
        self.assertGreater(peak["right_wrist"][0], peak["right_elbow"][0] + 10)


if __name__ == '__main__': unittest.main()
