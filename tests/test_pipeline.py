import io, unittest
from PIL import Image, ImageDraw
from pharma_vision.app.pipeline import run_pipeline
class T(unittest.TestCase):
    def test_end_to_end_free(self):
        img=Image.new("RGB",(900,1200),"white"); d=ImageDraw.Draw(img)
        for i,t in enumerate(["Augmentin 1g tab","Conventin 300"]):
            d.text((60,150+i*200),t,fill="black")
        buf=io.BytesIO(); img.save(buf,format="PNG")
        out=run_pipeline(buf.getvalue(),[
          {"provider":"gemini_free","lines":["Augmentin 1g","Conventin 300"],"cost_usd":0},
          {"provider":"ocr_space_free","lines":["Augmentin 1g"],"cost_usd":0}])
        self.assertEqual(out["total_cost_usd"],0)
        self.assertTrue(all(not i["confirmed"] for i in out["items"]))
        self.assertTrue(any(i["agreement"]=="consensus" for i in out["items"]))
if __name__=="__main__": unittest.main()
