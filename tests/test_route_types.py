import numpy as np
import pytest
from crashcommute import route_types


def test_boundaries_gaps_and_conflicts():
    assert route_types.edge_types(5,[[0,2,3],[2,4,6]]).tolist()==[3,3,6,6]
    assert route_types.edge_types(5,[[0,1,3],[3,4,6]]).tolist()==[3,0,0,6]
    assert route_types.edge_types(5,[[0,3,3],[1,2,6]]).tolist()==[3,0,3,0]


@pytest.mark.parametrize('intervals',[None,[],{},[[0,5,3]],[[1,0,3]],[[0,1,True]],[[0.,1,3]],[[0,1,99]],[[0,1]],[[0,1,3],['a',2,6]]])
def test_missing_or_malformed_metadata_does_not_authorize_matching(intervals):
    assert np.all(route_types.edge_types(3,intervals)==0)


def test_explicit_unknown_differs_from_missing_provenance():
    assert route_types.edge_types(3,[[0,1,0]],unassigned=-1).tolist()==[0,-1]
    assert route_types.edge_types(3,[[0,2,0]],unassigned=-1).tolist()==[0,0]
