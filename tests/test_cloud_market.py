import json, unittest, tempfile
from pathlib import Path
from cloud_display import apply_cloud_display

class CloudMarketTests(unittest.TestCase):
 def test_replacement_does_not_stitch_legacy_values(self):
  with tempfile.TemporaryDirectory() as tmp:
   new=[{'date':'2026-10-15','value':1}]
   cloud={'modelVersion':'cloud-v2','asOf':'2026-10-15','inputs':{'equity':new},'fundEstablishment20D':new,'northboundMA5':new,'methodologyChanges':['changed']}
   Path(tmp,'cloud-market-inputs.json').write_text(json.dumps(cloud))
   payload={'cards':[],'series':[{'id':'new-equity-fund-shares','points':[{'date':'2020-01-01','value':999}]}]}
   result=apply_cloud_display(payload,tmp)
   series=next(s for s in result['series'] if s['id']=='new-equity-fund-shares')
   self.assertEqual(series['points'],new)
   self.assertEqual(series['unit'],'只')
   self.assertEqual(result['methodologyChanges'],['changed'])

if __name__=='__main__':unittest.main()
