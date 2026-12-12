from pathlib import Path
import json
import unittest

from service.policy import decide, query, validate


class StallPhotoExperimentTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[1] / 'fixtures/inputs.json'
        self.profile = json.loads(path.read_text())
        self.rows = [validate(row) for row in self.profile['rows'][:-1]]
        self.request = query(self.profile['query'])

    def test_sticky_actor_uses_trial_variant(self):
        self.assertEqual(decide(self.rows, self.request)['confirmation_layout'], 'overlay-compare')
        self.assertEqual(decide(self.rows[::-1], self.request), decide(self.rows, self.request))

    def test_other_market_canary_not_a_competing_trial(self):
        self.assertEqual(decide(self.rows, self.request)['used'], ['overlay-east'])

    def test_overlap_fails_closed_and_names_both_claims(self):
        conflicting = {**self.rows[1], 'first_bucket': 3800}
        result = decide([self.rows[0], conflicting], self.request)
        self.assertEqual(result['delivery_reason'], 'mutex_overlap')
        self.assertEqual(result['used'], ['overlay-east', 'thumbnail-west'])
        self.assertEqual(result['conflicting_span'], [3800, 5000])

    def test_scope_expires_to_side_by_side(self):
        result = decide(self.rows[1:], self.request)
        self.assertEqual(result['delivery_reason'], 'outside_rollout')
        self.assertEqual(result['confirmation_layout'], 'side-by-side')

    def test_ratio_drift_stops_new_exposures(self):
        request = {**self.request, 'market': 'HILL'}
        self.assertEqual(decide(self.rows, request)['delivery_reason'], 'exposure_allocation_drift')

    def test_out_of_window_counts_do_not_open_the_guard(self):
        result = decide(self.rows, {**self.request, 'at': 3221})
        self.assertEqual(result['delivery_reason'], 'guard_window_unavailable')

    def test_aligned_windows_required(self):
        row = self.rows[0]
        row['control_metrics']['completion'] += 1
        self.assertEqual(decide([row], self.request)['delivery_reason'], 'unaligned_reporting_windows')

    def test_absolute_resubmission_ceiling(self):
        row = self.rows[0]
        row['treatment_metrics']['resubmits'] = 13
        self.assertEqual(decide([row], self.request)['delivery_reason'], 'photo_resubmission_regression')

    def test_sparse_exposure_window_is_not_evidence_of_safety(self):
        self.rows[0]['min_observations'] = 1000
        self.assertEqual(decide(self.rows, self.request)['delivery_reason'], 'guard_window_small')

    def test_auditor_gets_exposure_and_resubmission_denominators(self):
        evidence = decide(self.rows, self.request)['window_evidence']
        self.assertEqual(evidence['control_exposures'] + evidence['treatment_exposures'], 502)
        self.assertEqual(evidence['window_age'], 80)
        self.assertEqual(evidence['missing_treatment_exposures'], -1)
        self.assertEqual(evidence['resubmission_bps'], 357.14)

    def test_misaligned_metrics_report_skew_without_combining_rates(self):
        self.rows[0]['treatment_metrics']['completion'] += 20
        evidence = decide(self.rows, self.request)['window_evidence']
        self.assertEqual(evidence['window_end_skew'], 20)
        self.assertNotIn('observed_treatment_bps', evidence)

    def test_invalid_resubmissions_cannot_exceed_exposures(self):
        row = self.rows[0]
        row['treatment_metrics']['resubmits'] = 253
        with self.assertRaises(ValueError):
            validate(row)
