import json

import numpy as np
import pytest

from spheremet10.global_5day import load_inputs
from spheremet10.global_gfs_inputs import coarsen


def test_global_area_coarsening_preserves_constant_and_periodic_boundary():
    raw=np.full((721,1440),2.,dtype=np.float32)
    out=coarsen(raw)
    assert out.shape==(180,360)
    np.testing.assert_array_equal(out,2.)
    raw[:,720]=6.
    out=coarsen(raw)
    np.testing.assert_allclose(out[:,[0,-1]],2.5)
    np.testing.assert_allclose(out[:,1:-1],2.)


def test_tail_is_explicit_and_preserves_three_hour_radiation(tmp_path):
    for lead in (115,116,117,118,119,120,123,126):
        width=1 if lead<=120 else 3
        fields={
            "ghi_wm2":np.array([[100+lead]],np.float32),
            "temp_c":np.array([[float(lead)]],np.float32),
            "span":[lead-width,lead],
            "provenance":json.dumps({"available_at":"2026-12-03T08:00:00Z"}),
        }
        np.savez(tmp_path/f"f{lead:03d}.npz",**fields)
    with pytest.raises(ValueError,match="Native GFS hourly"):
        load_inputs(tmp_path,120,124,False)
    fields,_=load_inputs(tmp_path,120,124,True)
    np.testing.assert_array_equal(fields["temp_c"].ravel(),[120,121,122,123,124])
    np.testing.assert_array_equal(fields["ghi_wm2"].ravel(),[220,223,223,223,226])
