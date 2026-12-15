import unittest
from pharma_vision.app.retrieval import retrieve
class TestTypedIndex(unittest.TestCase):
    def test_multi_type_name_not_claimed_brand(self):
        import json, tempfile
        from pharma_vision.app.retrieval import clear_index_cache
        raw={"amoxicillin":{"display_name":"Amoxicillin","forms":["capsule"],
             "strengths":[],"ingredients":["Amoxicillin"],"brands":["Amoxil"],
             "sources":["drugeye_egypt","openfda_ndc"],
             "key_types":["active_ingredient","brand","generic"]},
             "clavulanic acid":{"display_name":"Clavulanic Acid","forms":[],
             "strengths":[],"ingredients":["Clavulanic Acid"],
             "brands":["Augmentin"],"sources":["drugeye_egypt"],
             "key_types":["active_ingredient"]}}
        fh=tempfile.NamedTemporaryFile("w",suffix=".json",delete=False)
        json.dump(raw,fh); fh.close(); clear_index_cache()
        r=retrieve("Amoxicillin",index_path=fh.name)
        self.assertEqual(r["candidates"][0]["matched_key_type"],"generic")
        # Per-source category rows remain distinct by design.
        sources={c["source_id"] for c in r["candidates"]
                 if c["name"]=="Amoxicillin"}
        self.assertEqual(len(sources),2)
        r=retrieve("Clavulanic Acid",index_path=fh.name)
        self.assertEqual(r["candidates"][0]["matched_key_type"],
                         "active_ingredient")
        self.assertLessEqual(r["candidates"][0]["score"],0.84)
if __name__=="__main__":
    unittest.main()
