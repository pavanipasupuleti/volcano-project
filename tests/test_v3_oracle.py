"""Sanity checks for the independent restricted-schema evaluation oracle."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from verify_v3_model import fits


def snapshot():
    node={'metadata':{'name':'node','labels':{}},'spec':{},
          'status':{'allocatable':{'cpu':'2000m','memory':'1000','pods':'10'},'conditions':[{'type':'Ready','status':'True'}]}}
    pods=[{'metadata':{'name':f'worker-{i}','ownerReferences':[{'uid':'job'}]},
           'spec':{'containers':[{'resources':{'requests':{'cpu':'1000m','memory':'100'}}}]},'status':{'phase':'Pending'}} for i in range(2)]
    return {'job':{'metadata':{'uid':'job'},'spec':{'tasks':[{'replicas':2}]}},'nodes':{'items':[node]},'pods':{'items':pods}}


class OracleTests(unittest.TestCase):
    def test_joint_placement_accounts_for_background_reservations(self):
        evidence=snapshot()
        self.assertTrue(fits(evidence))
        reservation=deepcopy(evidence['pods']['items'][0])
        reservation['metadata']={'name':'other','ownerReferences':[{'uid':'other-job'}]}
        reservation['spec']['nodeName']='node'
        evidence['pods']['items'].append(reservation)
        self.assertFalse(fits(evidence))

    def test_orphan_reservation_is_not_silently_ignored(self):
        evidence=snapshot()
        evidence['pods']['items'][0]['spec']['nodeName']='missing'
        with self.assertRaisesRegex(ValueError,'absent node'):fits(evidence)

    def test_unsupported_affinity_is_not_assumed_feasible(self):
        evidence=snapshot()
        evidence['pods']['items'][0]['spec']['affinity']={'nodeAffinity':{'required':True}}
        self.assertIsNone(fits(evidence))
