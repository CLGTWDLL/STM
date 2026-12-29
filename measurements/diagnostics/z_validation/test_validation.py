"""Fault and stream tests. No serial operations."""
from pathlib import Path
import unittest
import numpy as np
from validate import ROOT, baseline, replay_iz, DATA
import json

class Validation(unittest.TestCase):
    def test_controls(self):
        b=baseline(ROOT/'runs'/'fixed_20261228_231821_706941')
        self.assertEqual(b['frames'],1455)
        self.assertEqual(b['replay_report']['final']['state'],0)
        self.assertLess(b['raw']['peak_abs_all_pA'],2000)
    def test_no_prediction_from_the_future(self):
        a=np.loadtxt(DATA/'IZ_20261228_015612.csv',skiprows=1,delimiter=',')
        r=replay_iz(a[:,0],a[:,2])
        self.assertEqual(r['reason'],'candidate_stop_needs_independent_repeat')
        k=r['consumed']
        self.assertEqual(k,58)
        self.assertEqual(replay_iz(a[:k,0],a[:k,2]),r)
        self.assertEqual(replay_iz(a[:k-1,0],a[:k-1,2])['reason'],'end_no_candidate')
    def test_limits(self):
        for v in [2.,-2.,5.2,-3.0]:
            r=replay_iz(np.arange(4),np.array([.1,v,.1,.1]))
            self.assertEqual((r['consumed'],r['reason']),(2,'current_stop'))
    def test_bad_samples(self):
        for bad in [float('nan'),float('inf')]:
            self.assertEqual(replay_iz(np.arange(3),np.array([.1,bad,.1]))['reason'],'invalid_sample')
        for x in [[1,2,2],[1,2,4],[5,4,5]]:
            self.assertEqual(replay_iz(np.array(x),np.ones(3))['reason'],'missing_or_reversed_step')
    def test_no_constant_position_false_positives(self):
        m=np.loadtxt(ROOT/'runs'/'fixed_20261228_231821_706941'/'current.csv',delimiter=',',skiprows=1)
        self.assertEqual(replay_iz(m[:,4],m[:,12])['reason'],'missing_or_reversed_step')
    def test_fixture(self):
        d=json.loads((ROOT/'engine_results.json').read_text('utf8'))
        self.assertTrue(d['simulation_only'])
        self.assertEqual(len(d['tests']),8)
        self.assertEqual(len(d['proposed']),13)
        self.assertFalse(next(r for r in d['proposed'] if r['case']=='unknown-gap')['stepped'])
        self.assertTrue(all(r['final_z']==40000 for r in d['proposed']))
        self.assertTrue(all(r['restored']==r['host_return_requested'] for r in d['tests']))
if __name__=='__main__':unittest.main()
