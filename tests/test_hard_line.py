import io, sys, unittest
sys.path.insert(0, "src")
from PIL import Image, ImageDraw
from pharma_vision.app.hard_line import (
    build_reread_prompt, crop_line, parse_reread, reread_hard_lines,
    select_hard_items)

def synthetic():
    img = Image.new("RGB", (400, 200), "white")
    d = ImageDraw.Draw(img)
    d.text((40, 90), "Condiche", fill="black")
    out = io.BytesIO(); img.save(out, "JPEG"); return out.getvalue()

ITEM = {"raw": "condiche", "state": "ambiguous_abstain",
        "bbox": {"x": 0.1, "y": 0.45, "w": 0.3, "h": 0.08},
        "candidates": [{"name": "Candicure", "score": 0.71},
                       {"name": "Prodichef", "score": 0.71}]}

class T(unittest.TestCase):
    def test_only_abstained_selected(self):
        items = [ITEM, {"raw": "suprax", "state": "review"}]
        self.assertEqual(select_hard_items(items), [ITEM])

    def test_crop_upscales_and_pads(self):
        crop = crop_line(synthetic(), ITEM["bbox"])
        img = Image.open(io.BytesIO(crop))
        # line is 120x16 px; padded wider/taller, then x3
        self.assertGreater(img.width, 360)
        self.assertGreater(img.height, 48)

    def test_prompt_offers_none_and_candidates(self):
        p = build_reread_prompt("condiche", ITEM["candidates"])
        self.assertIn("Candicure", p); self.assertIn("NONE", p)
        self.assertIn("letter by letter", p)

    def test_parse_match_only_listed_candidate(self):
        ok = parse_reread("RAW: Condiche\nMATCH: Candicure", ITEM["candidates"])
        self.assertEqual(ok["matched_candidate"], "Candicure")
        invented = parse_reread("RAW: X\nMATCH: InventedDrug", ITEM["candidates"])
        self.assertIsNone(invented["matched_candidate"])
        none = parse_reread("RAW: Condiche\nMATCH: NONE", ITEM["candidates"])
        self.assertIsNone(none["matched_candidate"])

    def test_reread_never_confirms(self):
        seen = {}
        def reader(crop, prompt):
            seen["crop"] = crop; seen["prompt"] = prompt
            return "RAW: Condiche\nMATCH: Candicure"
        out = reread_hard_lines(synthetic(), [ITEM], reader,
                                consented_anonymized=True)
        line = out["hard_lines"][0]
        self.assertEqual(line["matched_candidate"], "Candicure")
        self.assertFalse(line["confirmed"])
        self.assertTrue(line["requires_pharmacist_review"])
        self.assertEqual(line["state_after"], "ambiguous_abstain")
        self.assertTrue(seen["crop"])

    def test_no_bbox_skipped_not_guessed(self):
        item = {k: v for k, v in ITEM.items() if k != "bbox"}
        out = reread_hard_lines(synthetic(), [item],
                                lambda c, p: "RAW: x\nMATCH: NONE",
                                consented_anonymized=True)
        self.assertEqual(out["hard_lines"][0]["reason"], "no_bbox")

    def test_real_patient_refused_without_consent_basis(self):
        with self.assertRaises(PermissionError):
            reread_hard_lines(synthetic(), [ITEM],
                              lambda c, p: "", real_patient=True)

if __name__ == "__main__":
    unittest.main()

class AssignBboxes(unittest.TestCase):
    def test_order_mapping(self):
        from pharma_vision.app.hard_line import assign_bboxes
        items=[{"raw":"a"},{"raw":"b"},{"raw":"c"}]
        regions=[{"bbox":{"x":0,"y":0.6,"w":1,"h":0.1}},
                 {"bbox":{"x":0,"y":0.1,"w":1,"h":0.1}},
                 {"bbox":{"x":0,"y":0.35,"w":1,"h":0.1}}]
        out=assign_bboxes(items,regions)
        self.assertEqual([i["bbox"]["y"] for i in out],[0.1,0.35,0.6])
