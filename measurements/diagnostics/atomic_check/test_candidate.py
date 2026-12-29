"""Offline mathematical controls. Nothing is exported to the acquisition tree."""
import json
import unittest

import numpy as np

if __package__:
    from .candidate import analyze
else:
    from candidate import analyze


def triangular(shape=(128, 128), angle=17., radius=.16):
    y, x = np.indices(shape)
    theta = np.deg2rad(angle) + np.arange(3)*np.pi/3
    return sum(np.cos(2*np.pi*radius*(x*np.cos(t)+y*np.sin(t))+delta)
               for t, delta in zip(theta, (.3, .1, -.2)))


class CandidateTests(unittest.TestCase):
    def check(self, a, expected=False):
        d = analyze(a)
        json.dumps(d, allow_nan=False)
        self.assertIs(d['candidate'], expected, d)
        self.assertEqual(len(d['vectors']), 3 if expected else 0)
        return d

    def test_noisy_rotated_lattice(self):
        y, x = np.indices((128, 128))
        a = triangular() + np.random.default_rng(707).normal(0, 1.1, x.shape)
        a += .08*x - .07*y + 200
        unchanged = a.copy()
        d = self.check(a, True)
        self.assertEqual(d['reason'], 'spectral_candidate_only')
        self.assertGreaterEqual(d['quadrants'], 3)
        self.assertLess(d['closure_bins'], 1.0)
        self.assertTrue(np.array_equal(a, unchanged))
        np.testing.assert_allclose(np.linalg.norm(d['vectors'], axis=1),
                                   np.full(3, .16*128), atol=.4)

    def test_unequal_shape_equal_pixel_size(self):
        shape = (96, 160)
        d = self.check(triangular(shape, angle=30.), True)
        q = np.asarray(d['vectors']) / shape[::-1]
        np.testing.assert_allclose(np.linalg.norm(q, axis=1),
                                   np.full(3, .16), atol=.001)

    def test_bad_or_blank_input(self):
        for a in (None, 'x', [[1], [1, 2]], np.ones(128), np.zeros((128, 128)),
                  np.ones((8, 128)), np.full((128, 128), np.inf),
                  np.full((128, 128), np.nan), np.indices((128, 128))[0]):
            self.check(a)

    def test_independent_noise(self):
        rng = np.random.default_rng(606)
        for _ in range(10):
            self.check(rng.standard_normal((128, 128)))

    def test_one_dimensional_folds(self):
        y, x = np.indices((128, 128))
        for step in (-12.125, -37.125, -48.875, -54.):
            phase = 2*np.pi*(22.53*x + step*y)/128
            self.check(np.cos(phase)+.44*np.cos(3*phase+.65)
                       + .11*np.cos(19*phase)+.10*np.sin(21*phase))

    def test_exact_hexagon_from_folded_single_wave(self):
        # Choose q satisfying 4q - R60(q) = (1, 0). Orders 1, 3, 4 of
        # one periodic waveform therefore look like a triangular triplet.
        y, x = np.indices((128, 128))
        p = 2*np.pi*(3.5*x + np.sqrt(.75)*y)/13
        d = self.check(np.cos(p) + np.cos(3*p) + np.cos(4*p))
        self.assertEqual(d['reason'], 'harmonic_alias_possible')

    def test_stripes_and_square_grid(self):
        y, x = np.indices((128, 128))
        d = self.check(np.cos(2*np.pi*y/6.)*12 + triangular())
        self.assertEqual(d['reason'], 'single_axis_dominates')
        self.check(np.cos(2*np.pi*y/6.) + np.cos(2*np.pi*x/6.))

    def test_one_patch_not_a_frame(self):
        a = triangular()
        a[:64] = 0
        a[:, 64:] = 0
        d = self.check(a)
        self.assertEqual(d['reason'], 'inconsistent_quadrants')

    def test_trailing_padding_and_band_edges(self):
        a = triangular()
        a[-1:] = 0
        self.assertEqual(self.check(a)['reason'], 'possible_zero_padding')
        x = np.indices((128, 128))[1]
        edge = self.check(np.cos(2*np.pi*8*x/128))
        self.assertLessEqual(edge['peaks'][0]['band_power'], 1.)

    def test_phase_incompatible_quadrants(self):
        a = triangular()
        a[64:] *= -1
        self.check(a)


if __name__ == '__main__':
    unittest.main()
