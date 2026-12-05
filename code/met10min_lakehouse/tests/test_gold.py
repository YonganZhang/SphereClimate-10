from itertools import combinations, islice
from unittest import TestCase
from unittest.mock import patch

import numpy as np
import pandas as pd
import pyarrow as pa
import torch
from torch.utils.data import DataLoader

from met10min_lakehouse.clearsky_baseline import scores
from met10min_lakehouse.gold import FEATURE_VIEW_VERSION, PRIORS, SPHERE, gold_manifest, gold_root
from met10min_lakehouse.lake import Lakehouse, read_json
from met10min_lakehouse.splits import FOLDS, build_splits, distance, key
from met10min_lakehouse.torch_dataset import GoldWindowDataset

class TrainingGold(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lake=Lakehouse()
        cls.manifest=gold_manifest(cls.lake,"s0001")
        cls.split=read_json(gold_root(cls.lake,"s0001")/"splits.json")

    def dataset(self, task="solar", **kwargs):
        options=dict(lake=self.lake,snapshot_id="s0001",feature_view_version=FEATURE_VIEW_VERSION,
                     split_id=self.split["splits"][f"{task}/spatial_block_10deg"]["split_id"],fold="test")
        return GoldWindowDataset(**(options|kwargs))

    def test_queries_and_split_contract(self):
        with self.lake.connection("s0001") as conn:
            n_solar=conn.execute("""SELECT count(*) FROM gold_solar_core WHERE ghi_wm2_available""").fetchone()[0]
            n_wind=conn.execute("""SELECT count(*) FROM gold_wind_core WHERE wind_speed_ms_available""").fetchone()[0]
            self.assertEqual((n_solar,n_wind),(1833154,2831390))
        self.assertEqual(build_splits(self.lake),self.split)
        parts={key(row):row for row in self.manifest["partitions"]}
        for entry in self.split["splits"].values():
            for a,b in combinations(FOLDS,2):
                self.assertFalse({entry["groups"][s] for s in entry["folds"][a]}
                                 & {entry["groups"][s] for s in entry["folds"][b]})
                if entry["buffer_km"]:
                    self.assertTrue(all(distance(parts[x],parts[y])>=entry["buffer_km"]
                        for x in entry["folds"][a] for y in entry["folds"][b]))
            if entry["held_source"]:
                self.assertTrue(all(s in entry["folds"]["test"] for s in entry["groups"]
                                    if s.split("/")[0]==entry["held_source"]))

    def test_shapes_and_batch_boundaries(self):
        for task,width in (("solar",5),("wind",6)):
            small=list(islice(iter(self.dataset(task,batch_rows=3)),10))
            large=list(islice(iter(self.dataset(task,batch_rows=4096)),10))
            self.assertEqual(len(small),10)
            for a,b in zip(small,large):
                self.assertEqual([tuple(t.shape) for t in a],[(2,width),(2,width),(5,1),(5,1),(7,2),(3,)])
                self.assertEqual(a[1].dtype,torch.bool)
                self.assertEqual(a[3].dtype,torch.bool)
                for x,y in zip(a,b):
                    torch.testing.assert_close(x,y)
            loaded=next(iter(DataLoader(self.dataset(task),batch_size=4,num_workers=0)))
            self.assertEqual(tuple(loaded[0].shape),(4,2,width))

    def test_targets_cannot_enter_inputs_or_physics(self):
        model=self.dataset()
        part=model.partitions[0]
        time=pd.date_range("2020-06-01T00:00Z",periods=7,freq="10min")
        def arrow(middle):
            fields={"timestamp_utc":time}
            for feature in model.input_columns:
                fields[feature]=[1.,*([middle]*5),2.]
                fields[feature+"_available"]=[True]*7
            fields.update({name:[0.5]*7 for name in (*PRIORS,*SPHERE)})
            return pa.record_batch(fields)
        with patch("met10min_lakehouse.torch_dataset.iter_arrow_batches",return_value=iter([(part,arrow(7))])):
            known=next(iter(model))
        with patch("met10min_lakehouse.torch_dataset.iter_arrow_batches",return_value=iter([(part,arrow(99))])):
            changed=next(iter(model))
        for index in (0,1,3,4,5):
            torch.testing.assert_close(known[index],changed[index])
        self.assertFalse(torch.equal(known[2],changed[2]))
        with self.assertRaisesRegex(ValueError,"available_at"):
            self.dataset(mode="forecast")

    def test_full_day_score_and_shared_support(self):
        times=pd.date_range("2020-06-01T00:00Z",periods=144,freq="10min")
        clear=np.square(np.arange(144))+1.
        day=pd.DataFrame(dict(timestamp_utc=times,ghi_wm2=clear*.5,ghi_clear_wm2=clear,cos_zenith=1.))
        n,raw,physics,*_=scores(day)
        self.assertEqual(n,115)
        self.assertGreater(raw,0)
        self.assertAlmostEqual(physics,0)
        day.loc[10,"ghi_wm2"]=np.nan
        self.assertIsNone(scores(day))
