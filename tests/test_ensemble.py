import unittest
from pharma_vision.app.ensemble import (combine_readings, PROVIDERS,
    build_vision_request, parse_vision_response, read_with_gateway)
class T(unittest.TestCase):
    def test_consensus_and_single(self):
        r=combine_readings([
          {"provider":"gemini_free","lines":["Augmentin 1g","Conventin 300"],"cost_usd":0},
          {"provider":"azure_read_free","lines":["Augmentin 1g","Coversyl 5"],"cost_usd":0}])
        by={l["text"]:l for l in r["lines"]}
        self.assertEqual(by["augmentin 1g"]["agreement"],"consensus")
        self.assertEqual(by["conventin 300"]["agreement"],"single_source")
    def test_real_patient_refuses_free_cloud(self):
        r=combine_readings([{"provider":"gemini_free","lines":["X"],"cost_usd":0},
                            {"provider":"tesseract_local","lines":["X"],"cost_usd":0}],real_patient=True)
        self.assertEqual(r["providers_used"],["tesseract_local"])
        self.assertEqual(len(r["providers_refused"]),1)
    def test_registry(self): self.assertIn("qwen_local",PROVIDERS)
    def test_openrouter_models_are_distinct_voices(self):
        # Three models behind one key must vote as three providers.
        r=combine_readings([
          {"provider":"openrouter_nemotron_vl_free","lines":["Suprax 400"],"cost_usd":0},
          {"provider":"openrouter_gemma4_free","lines":["Suprax 400"],"cost_usd":0},
          {"provider":"gemini_free","lines":["Suprax 400"],"cost_usd":0}])
        line=r["lines"][0]
        self.assertEqual(line["agreement"],"consensus")
        self.assertEqual(len(line["providers"]),3)
    def test_build_and_parse_vision(self):
        url,payload=build_vision_request(
            "openrouter","openrouter_nemotron_vl_free","QUJD")
        self.assertTrue(url.startswith("https://openrouter.ai/"))
        self.assertTrue(payload["model"].endswith(":free"))
        img=payload["messages"][0]["content"][1]["image_url"]["url"]
        self.assertTrue(img.endswith("QUJD"))
        out=parse_vision_response("openrouter_nemotron_vl_free",
            {"choices":[{"message":{"content":"- Suprax 400\nRowachol\n"}}]})
        self.assertEqual(out["lines"],["Suprax 400","Rowachol"])
        self.assertEqual(out["cost_usd"],0)
    def test_gateway_mismatch_and_real_patient_refusal(self):
        with self.assertRaises(ValueError):
            build_vision_request("groq","openrouter_gemma4_free","QUJD")
        called=[]
        def transport(url,payload,key):
            called.append(url); return {"choices":[{"message":{"content":"X"}}]}
        with self.assertRaises(PermissionError):
            read_with_gateway("groq","groq_llama4_scout_free","QUJD","k",
                              real_patient=True,transport=transport)
        self.assertEqual(called,[])  # refused before any network call
        out=read_with_gateway("groq","groq_llama4_scout_free","QUJD","k",
                              transport=transport)
        self.assertEqual(out["provider"],"groq_llama4_scout_free")
if __name__=="__main__": unittest.main()
