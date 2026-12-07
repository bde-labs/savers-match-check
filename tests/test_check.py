from __future__ import annotations

import copy
import json
import subprocess
import sys
import unittest
from decimal import Decimal
from unittest.mock import patch
from io import StringIO

from savers_match_check.core import Invalid, evaluate, household_schema, load, rules_schema
from savers_match_check.__main__ import main

class CheckTests(unittest.TestCase):
    def setUp(self):
        self.raw = load('samples/clean.json')
        self.rules = rules_schema(load('RULES.json'))

    def run_house(self, h=None):
        h = household_schema(copy.deepcopy(h or self.raw), self.rules)
        return evaluate(h, self.rules[2027], 'sample')

    def expected(self, h=None, index=0):
        return self.run_house(h)['people'][index]['expected']

    def cli(self, *args):
        return subprocess.run([sys.executable, '-B', '-m', 'savers_match_check', *args], capture_output=True, text=True)

    def joint(self):
        h = copy.deepcopy(self.raw)
        h['filing_status'] = 'mfj'
        p = copy.deepcopy(h['people'][0]); p['id'] = 'p2'
        h['people'].append(p); h['stated']['p2'] = copy.deepcopy(h['stated']['p1'])
        return h

    def test_notice_example_1_single_285(self):
        self.assertEqual((self.expected()['pct'], self.expected()['match']), (19, '285.00'))
        self.assertEqual(self.run_house()['findings'], [])

    def test_unrounded_275_flagged(self):
        h = load('samples/drift.json'); f = self.run_house(h)['findings']
        self.assertEqual([x['severity'] for x in f], ['error', 'warning', 'error'])
        self.assertIn('unrounded reduction', f[1]['message'])

    def test_notice_example_2_joint_140_and_280(self):
        h = self.joint(); h['magi_parts']['agi'] = '63000'; h['people'][0]['contributions'][0]['amount'] = '1000'; h['people'][1]['contributions'][0]['amount'] = '2000'
        self.assertEqual([(self.expected(h, i)['pct'], self.expected(h, i)['match']) for i in (0, 1)], [(14, '140.00'), (14, '280.00')])

    def test_end_of_range_excluded(self):
        self.raw['magi_parts']['agi'] = '35500'
        self.assertEqual((self.expected()['eligible'], self.expected()['pct'], self.expected()['match']), (False, 0, '0.00'))

    def test_one_dollar_below_end_is_1_pct(self):
        self.raw['magi_parts']['agi'] = '35499'; self.raw['people'][0]['contributions'][0]['amount'] = '2000'
        self.assertEqual((self.expected()['pct'], self.expected()['match']), (1, '20.00'))

    def test_hoh_full_50_pct(self):
        self.raw['filing_status'] = 'hoh'; self.raw['magi_parts']['agi'] = '30750'; self.raw['people'][0]['contributions'][0]['amount'] = '2000'
        self.assertEqual((self.expected()['pct'], self.expected()['match']), (50, '1000.00'))

    def test_distribution_lookback_notice_example(self):
        p = self.raw['people'][0]; p['contributions'][0]['amount'] = '2000'; p['distributions'] = [{'date':'2025-01-01','amount':'500','code':'taxable'}, {'date':'2028-10-15','amount':'900','code':'taxable'}]
        self.assertEqual(self.expected()['qualified_contributions'], '600.00')

    def test_rollover_and_loan_not_counted(self):
        self.raw['people'][0]['distributions'] = [{'date':'2027-01-01','amount':'500','code':c} for c in ('rollover', 'loan_72p')]
        self.assertEqual(self.expected()['qualified_contributions'], '1500.00')

    def test_spouse_distribution_needs_joint_both_years(self):
        h = self.joint(); h['people'][1]['distributions'] = [{'date':'2026-01-01','amount':'500','code':'taxable'}]
        for years, value in [([], '1500.00'), ([2027], '1500.00'), ([2026], '1000.00'), ([2026, 2027], '1000.00')]:
            h['spouse_joint_years'] = years
            self.assertEqual(self.expected(h)['qualified_contributions'], value)

    def test_mfj_current_year_spouse_distribution_counts_without_joint_list(self):
        # filing_status mfj already proves the contribution year was joint.
        h = self.joint(); h['spouse_joint_years'] = []
        h['people'][1]['distributions'] = [{'date':'2027-06-01','amount':'500','code':'taxable'}]
        self.assertEqual(self.expected(h)['qualified_contributions'], '1000.00')
        h['spouse_joint_years'] = None
        self.assertEqual(self.expected(h)['qualified_contributions'], '1000.00')
        # A distribution after the tax year still needs its own joint year.
        h['people'][1]['distributions'] = [{'date':'2028-03-01','amount':'500','code':'taxable'}]
        self.assertEqual(self.expected(h)['qualified_contributions'], '1500.00')
        h['spouse_joint_years'] = [2028]
        self.assertEqual(self.expected(h)['qualified_contributions'], '1000.00')

    def test_cap_after_reduction(self):
        p = self.raw['people'][0]; p['contributions'][0]['amount'] = '3000'; p['distributions'] = [{'date':'2027-01-01','amount':'1400','code':'taxable'}]
        self.assertEqual(self.expected()['qualified_contributions'], '1600.00')
        p['contributions'] = [{'date':'2027-01-01', 'amount':amount, 'kind':'ira'} for amount in ('99999999999999999999999999.99', '0.02')]
        p['distributions'][0]['amount'] = '99999999999999999999999999.99'
        self.assertEqual(self.expected()['qualified_contributions'], '0.02')

    def test_high_school_student_excluded(self):
        self.raw['people'][0]['full_time_student_months'] = 5
        self.assertFalse(self.expected()['eligible']); self.assertIn('full-time student', self.run_house()['findings'][0]['message'])

    def test_small_match_election_per_spouse(self):
        h = self.joint(); h['magi_parts']['agi'] = '0'; h['people'][0]['contributions'][0]['amount'] = '100'; h['people'][0]['elect_refundable_credit'] = True; h['people'][0]['destination'] = None
        self.assertEqual(self.expected(h)['refundable_credit'], '50.00'); self.assertEqual(self.expected(h, 1)['refundable_credit'], '0.00')

    def test_roth_destination_warns(self):
        r = self.cli('--rules', 'RULES.json', 'samples/roth_warning.json')
        self.assertEqual(r.returncode, 0); self.assertIn('Roth route not final in Notice 2026-48', r.stdout)

    def test_roth_401k_destination_errors(self):
        self.raw['people'][0]['destination'] = {'type': '401k_roth', 'accepts_match': True}
        findings = self.run_house()['findings']
        self.assertTrue(any(f['check'] == 'match-and-destination' and f['severity'] == 'error' and '401(k)' in f['message'] for f in findings))

    def test_prior_year_ira_contribution_by_deadline(self):
        p = self.raw['people'][0]
        p['contributions'] = [
            {'date': '2028-04-18', 'amount': '600', 'kind': 'ira', 'for_tax_year': 2027},
            {'date': '2028-03-01', 'amount': '400', 'kind': 'roth_ira', 'for_tax_year': 2027},
            {'date': '2028-04-19', 'amount': '300', 'kind': 'ira', 'for_tax_year': 2027},
            {'date': '2028-02-01', 'amount': '200', 'kind': '401k', 'for_tax_year': 2027},
            {'date': '2027-03-01', 'amount': '500', 'kind': 'ira', 'for_tax_year': 2026},
        ]
        self.assertEqual(self.expected()['qualified_contributions'], '1000.00')

    def test_negative_agi_allowed_other_magi_parts_nonnegative(self):
        self.raw['magi_parts']['agi'] = '-5000.50'
        res = self.run_house()
        self.assertEqual(res['magi'], '-5000.50')
        self.assertEqual((res['people'][0]['expected']['eligible'], res['people'][0]['expected']['pct']), (True, 50))
        for key in ('pretax_deferrals', 'deductible_ira', 'excluded_911_931_933'):
            h = copy.deepcopy(self.raw)
            h['magi_parts'][key] = '-1'
            with self.assertRaises(Invalid):
                household_schema(h, self.rules)

    def test_cli_clean_sample_exit_0(self):
        r = self.cli('--rules', 'RULES.json', 'samples/clean.json'); self.assertEqual((r.returncode, r.stdout), (0, ''))

    def test_cli_drift_sample_exit_1(self):
        r = self.cli('--rules', 'RULES.json', 'samples/drift.json'); self.assertEqual(r.returncode, 1)
        self.assertIn('expected=19%/285.00 stated=18.33%/275.00', r.stdout)

    def test_eligibility_age_dependent_and_nra_branches(self):
        for key, value in [('age_at_year_end', 17), ('claimed_as_dependent', True), ('nonresident_alien', True)]:
            h = copy.deepcopy(self.raw); h['people'][0][key] = value
            self.assertFalse(self.expected(h)['eligible']); self.assertEqual(self.run_house(h)['findings'][0]['check'], 'eligibility')
        self.raw['people'][0].update(nonresident_alien=True, resident_election=True)
        self.assertTrue(self.expected()['eligible'])

    def test_magi_four_parts_sum_and_mfs_qss_bands(self):
        self.raw['magi_parts'] = dict(agi='10000', pretax_deferrals='10000', deductible_ira='5000', excluded_911_931_933='5000')
        for status, pct in [('mfs', 19), ('qss', 50)]:
            self.raw['filing_status'] = status; self.assertEqual(self.expected()['pct'], pct); self.assertEqual(self.run_house()['magi'], '30000.00')

    def test_excluded_distribution_codes_and_testing_window(self):
        codes = ['rollover','trustee_transfer','loan_72p','corrective_401k8','corrective_401m6','excess_402g2','dividend_404k','returned_408d4','inherited_nonspouse']
        self.raw['people'][0]['distributions'] = [{'date':'2027-01-01','amount':'100','code':c} for c in codes] + [{'date':d,'amount':'100','code':'taxable'} for d in ('2024-12-31', '2028-10-16')]
        self.assertEqual(self.expected()['qualified_contributions'], '1500.00')

    def test_destination_missing_and_non_accepting_errors(self):
        for dest in (None, {'type':'ira','accepts_match':False}):
            self.raw['people'][0]['destination'] = dest
            self.assertTrue(any(f['check'] == 'match-and-destination' and f['severity'] == 'error' for f in self.run_house()['findings']))

    def test_invalid_refundable_credit_election_errors(self):
        self.raw['people'][0]['elect_refundable_credit'] = True
        self.assertTrue(any('election not allowed' in f['message'] for f in self.run_house()['findings']))

    def test_cent_half_up_rounding_boundary(self):
        self.raw['magi_parts']['agi'] = '0'; self.raw['people'][0]['contributions'][0]['amount'] = '0.01'
        self.assertEqual(self.expected()['match'], '0.01')

    def test_cli_missing_rules_and_missing_files_exit_2(self):
        for args in [(), ('samples/clean.json',), ('--rules','RULES.json'), ('--rules',), ('--rules', '', 'samples/clean.json'), ('--bad','--help'), ('--rules=', 'samples/clean.json')]:
            r = self.cli(*args); self.assertEqual(r.returncode, 2); self.assertEqual(r.stdout, '')
        self.assertEqual(self.cli('--help').returncode, 0)
        with patch('savers_match_check.__main__.load', side_effect=lambda path: load('RULES.json' if path == '-rules.json' else path)) as mocked_load:
            self.assertEqual(main(['--rules', '-rules.json', 'samples/clean.json']), 0)
            self.assertEqual(mocked_load.call_args_list[0].args, ('-rules.json',))

    def test_cli_json_output_and_multifile_atomic_isolation(self):
        r = self.cli('--json','--rules=RULES.json','samples/clean.json','samples/drift.json')
        data = json.loads(r.stdout); self.assertEqual(r.returncode, 1); self.assertEqual(data['summary'], {'files':2,'errors':2,'warnings':1}); self.assertEqual(data['files'][0]['findings'], [])
        r = self.cli('--rules','RULES.json','samples/clean.json','samples/invalid.json'); self.assertEqual((r.returncode, r.stdout), (2, ''))
        r = self.cli('--rules','RULES.json','--','samples/clean.json'); self.assertEqual(r.returncode, 0)

    def test_exit_2_schema_and_rules_validation(self):
        for mutate in [lambda h: h.update(tax_year=True), lambda h: h.update(extra=1), lambda h: h['people'][0].update(age_at_year_end=True), lambda h: h['magi_parts'].update(agi='1.001'), lambda h: h.update(spouse_joint_years=[2027,2027]), lambda h: h.update(return_due_date_with_extensions='2028-02-30')]:
            h = copy.deepcopy(self.raw); mutate(h)
            with self.assertRaises(Invalid): household_schema(h, self.rules)
        h = copy.deepcopy(self.raw)
        h['magi_parts']['agi'] = '999999999999999999999999999.99'
        h = household_schema(h, self.rules)
        self.assertEqual(evaluate(h, self.rules[2027], 'sample')['magi'], '999999999999999999999999999.99')
        big_digits = '9' * 5000
        long_doc = copy.deepcopy(self.raw)
        long_doc['people'][0]['age_at_year_end'] = '__LONG_AGE__'
        long_doc['magi_parts']['agi'] = '__LONG_AGI__'
        long_int_json = json.dumps(long_doc).replace('"__LONG_AGE__"', big_digits).replace('"__LONG_AGI__"', big_digits)
        with patch('builtins.open', return_value=StringIO(long_int_json)):
            loaded_long = load('unused')
        loaded_long = household_schema(loaded_long, self.rules)
        self.assertEqual(evaluate(loaded_long, self.rules[2027], 'sample')['magi'], big_digits + '.00')
        rules = load('RULES.json'); rules['years'][0]['max_pct'] = True
        with self.assertRaises(Invalid): rules_schema(rules)
        for token in ('1e2', 'NaN', 'Infinity', '-Infinity', '{"x":1,"x":2}'):
            with patch('builtins.open', return_value=StringIO(token)):
                with self.assertRaises(Invalid): load('unused')

if __name__ == '__main__':
    unittest.main()
