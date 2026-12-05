from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import pandas as pd
import yaml

from met10min_lakehouse import cli
from met10min_lakehouse.lake import CONFIG, ROOT, Lakehouse, admit_native, config, sha256

class LocalLakehouse(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.config=self.root/"config.yaml"
        self.config.write_text(CONFIG.read_text())
        self.kit=self.root/"kit"
        self.dataset=self.kit/"global_v1"
        self.warehouse=self.root/"warehouse"
        self.lake=Lakehouse(self.warehouse,self.config)
        path=self.dataset/"observations"/"source=abc"/"station=001.parquet"
        path.parent.mkdir(parents=True)
        values=pd.DataFrame({"timestamp_utc":pd.date_range("2020-06-01T00:00Z",periods=3,freq="10min"),
                             "source":"abc","station_id":"001","ghi_wm2":[0.,None,4.],
                             "wind_speed_ms":[2.,3.,None]})
        values.to_parquet(path,index=False)
        self.original=path
        (self.dataset/"dataset_manifest.json").write_text(json.dumps({"partitions":[{"source":"abc","station_id":"001",
                                    "rows":3,"valid":{"ghi_wm2":2,"wind_speed_ms":2}}]}))
        pd.DataFrame([dict(source="abc",station_id="001",lat=35,lon=139,native_freq_min=10)]).to_csv(
            self.dataset/"stations_metadata.csv",index=False)
        raw=self.kit/"raw_global_v1"
        (raw/"abc").mkdir(parents=True)
        (raw/"abc"/"fixture.txt").write_text("original observation fixture\n")
        (raw/"dataset_catalog.json").write_text(json.dumps({"abc":{"001":{"surface":"land","region":"test",
            "files":[{"file":"fixture.txt","url":"https://example.test/fixture"}]}}}))
        self.lake.publish(self.kit,"s0001","batch1")

    def command(self,*args):
        stream=io.StringIO()
        with redirect_stdout(stream):
            rc=cli.main(["--warehouse",str(self.warehouse),"--config",str(self.config),*args,"--json"])
        self.assertEqual(rc,0)
        return json.loads(stream.getvalue())

    def test_levels_and_export(self):
        catalog=self.command("catalog")
        self.assertEqual((catalog["snapshot_id"],catalog["stations"]),("s0001",1))
        profile=self.command("profile","--source","abc","--variable","ghi_wm2")
        self.assertEqual((profile["snapshot_id"],profile["valid"],profile["missing"]),("s0001",2,1))
        result=self.command("query","--source","abc","--variables","ghi_wm2,wind_speed_ms","--intersection")
        self.assertEqual(result["returned"],1)
        self.assertEqual(result["rows"][0]["station_id"],"001")
        export=self.command("query","--variables","ghi_wm2","--limit","2","--artifact")
        self.assertTrue(export["truncated"])
        self.assertEqual(export["sha256"],sha256(export["artifact"]))
        self.assertEqual(len(pd.read_parquet(export["artifact"])),2)
        self.assertEqual(sha256(self.original),self.lake.manifest("s0001")["partitions"][0]["sha256"])

    def test_typed_null_without_rewrite(self):
        data=yaml.safe_load(self.config.read_text())
        data["schema_version"]=2
        data["fields"]["new_feature"]={"id":"demo.feature.21","type":"FLOAT","unit":"1","bounds":[0,1]}
        self.config.write_text(yaml.safe_dump(data))
        result=self.command("query","--variables","new_feature")
        self.assertEqual(len(result["rows"]),3)
        self.assertTrue(all(row["new_feature"] is None for row in result["rows"]))
        with self.lake.connection("s0001") as conn:
            self.assertEqual(conn.execute('SELECT typeof(new_feature) FROM observations LIMIT 1').fetchone()[0],"FLOAT")
        snapshot=self.lake.path("s0001")
        item=self.lake.manifest("s0001")["partitions"][0]
        self.assertEqual(sha256(snapshot/item["path"]),item["sha256"])

    def test_atomic_rollback_keeps_pinned_reader(self):
        self.lake.publish(self.kit,"s0002","batch2")
        with self.lake.connection("s0002") as pinned:
            with patch("met10min_lakehouse.lake.os.replace",side_effect=OSError("simulated publish failure")):
                with self.assertRaises(OSError):
                    self.lake.rollback("batch1")
            self.assertEqual(self.command("catalog")["snapshot_id"],"s0002")
            result=self.command("rollback","--batch-id","batch1")
            self.assertEqual((result["previous"],result["snapshot_id"]),("s0002","s0001"))
            self.assertEqual(pinned.execute("SELECT snapshot_id FROM snapshot_info").fetchone()[0],"s0002")
        self.assertEqual(self.command("catalog","--snapshot","s0002")["snapshot_id"],"s0002")

    def test_non_divisor_is_quarantined(self):
        rules=config()["temporal"]
        self.assertFalse(admit_native(15,rules))
        self.assertTrue(admit_native(5,rules))
        file=self.dataset/"stations_metadata.csv"
        rows=pd.read_csv(file,dtype={"station_id":str})
        rejected=rows.assign(station_id="002",native_freq_min=15)
        pd.concat([rows,rejected]).to_csv(file,index=False)
        path=self.dataset/"dataset_manifest.json"
        data=json.loads(path.read_text())
        data["partitions"].append(dict(data["partitions"][0],station_id="002"))
        path.write_text(json.dumps(data))
        catalog=self.kit/"raw_global_v1"/"dataset_catalog.json"
        data=json.loads(catalog.read_text())
        data["abc"]["002"]=data["abc"]["001"]
        catalog.write_text(json.dumps(data))
        m=self.lake.publish(self.kit,"s0002","batch2")
        self.assertEqual(m["rows"],3)
        self.assertEqual(m["rejected"][0]["reason"],"TEMPORAL_NON_DIVISOR")

    def test_cohort_discards_numerically_degenerate_peers(self):
        from met10min_lakehouse.audit import cohort_flags
        peers=pd.DataFrame({"source":["a","b","b","b"],"station_id":["1","2","3","4"],
                            "month":1,"lat_band":4,"surface":"land","variable":"wind_speed_ms",
                            "mean":[1.,2.,2.+1e-10,2.-1e-10],"q05":0.,"q95":3.,"ramp_q95":.1,
                            "start":pd.Timestamp("2020-01-01T00:00Z"),"end":pd.Timestamp("2020-01-01T01:00Z")})
        self.assertTrue(cohort_flags(peers,config()["audit"]).empty)
        peers.loc[2,"mean"]=2.1
        peers.loc[3,"mean"]=1.9
        comparison=cohort_flags(peers,config()["audit"])
        self.assertEqual(len(comparison),1)
        self.assertTrue(comparison.flag.item())
