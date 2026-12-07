from __future__ import annotations

import datetime
import json
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from fractions import Fraction
from typing import Any, Dict, Iterable, List, NoReturn, Optional, Set, Tuple

CENT = Decimal('0.01')
STATUSES = {'single', 'mfs', 'hoh', 'mfj', 'qss'}
KINDS = {'ira', 'roth_ira', '401k', '403b', '457b_gov', 'simple', 'sep', 'voluntary_employee'}
CODES = {'taxable', 'rollover', 'trustee_transfer', 'loan_72p', 'corrective_401k8', 'corrective_401m6', 'excess_402g2', 'dividend_404k', 'returned_408d4', 'inherited_nonspouse'}
DESTINATIONS = {'ira', 'roth_ira', '401k_pretax', '401k_roth', '403b', '457b_gov'}

class Invalid(ValueError):
    pass

def fail(message: str) -> NoReturn:
    raise Invalid(message)

def pairs(items: List[Tuple[str, Any]]) -> Dict[str, Any]:
    result = {}
    for key, value in items:
        if key in result:
            fail('duplicate key')
        result[key] = value
    return result

def parse_int(token: str) -> int:
    sign = -1 if token.startswith('-') else 1
    digits = token[1:] if sign < 0 else token
    value = 0
    for start in range(0, len(digits), 9):
        chunk = digits[start:start + 9]
        value = value * (10 ** len(chunk)) + int(chunk)
    return sign * value

def parse_float(token: str) -> Decimal:
    if not re.fullmatch(r'-?[0-9]+\.[0-9]+', token):
        fail('invalid number')
    return Decimal(token)

def load(path: str) -> Any:
    try:
        with open(path, encoding='utf-8') as f:
            return json.loads(f.read(), object_pairs_hook=pairs, parse_int=parse_int,
                              parse_float=parse_float,
                              parse_constant=lambda token: fail('invalid constant'))
    except (OSError, UnicodeError, ValueError, RecursionError) as exc:
        raise Invalid('cannot read or parse JSON') from exc

def obj(value: Any, keys: Iterable[str], optional: Iterable[str] = ()) -> Dict[str, Any]:
    req = set(keys)
    allowed = req | set(optional)
    if not isinstance(value, dict) or not req.issubset(value) or not set(value).issubset(allowed):
        fail('invalid object keys')
    return value

def integer(value: Any, low: int, high: Optional[int] = 9999) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < low or (high is not None and value > high):
        fail('invalid integer')
    return value

def boolean(value: Any) -> bool:
    if not isinstance(value, bool):
        fail('invalid boolean')
    return value

def date(value: Any) -> datetime.date:
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
        fail('invalid date')
    try:
        return datetime.date.fromisoformat(value)
    except ValueError as exc:
        raise Invalid('invalid date') from exc

def number(value: Any, money: bool = True, allow_negative: bool = False) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, Decimal, str)):
        fail('invalid amount')
    if isinstance(value, str) and not re.fullmatch(r'-?[0-9]+(?:\.[0-9]+)?', value):
        fail('invalid amount')
    try:
        d = Decimal(value)
        if not d.is_finite() or (not allow_negative and d < 0) or (money and d.as_tuple().exponent < -2):
            fail('invalid amount')
        if not money:
            return d
        with localcontext() as context:
            context.prec = max(28, abs(d.adjusted()) + 3, len(d.as_tuple().digits))
            q = d.quantize(CENT)
            return Decimal('0.00') if q == 0 else q
    except (InvalidOperation, ValueError) as exc:
        raise Invalid('invalid amount') from exc


def ira_deadline(year: int) -> datetime.date:
    next_year = year + 1
    emancipation = datetime.date(next_year, 4, 16)
    if emancipation.weekday() == 5:
        observed_emancipation = datetime.date(next_year, 4, 15)
    elif emancipation.weekday() == 6:
        observed_emancipation = datetime.date(next_year, 4, 17)
    else:
        observed_emancipation = emancipation
    due = datetime.date(next_year, 4, 15)
    while due.weekday() >= 5 or due == observed_emancipation:
        due += datetime.timedelta(days=1)
    return due

def choice(value: Any, choices: Set[str]) -> str:
    if not isinstance(value, str) or value not in choices:
        fail('unknown code')
    return value

def rules_schema(data: Any) -> Dict[int, Dict[str, Any]]:
    obj(data, ['years'])
    if not isinstance(data['years'], list) or not data['years']:
        fail('invalid years')
    result = {}
    for row in data['years']:
        obj(row, ['tax_year', 'source', 'valid_from', 'valid_to', 'contribution_cap', 'max_pct', 'small_match_election_below', 'filing_statuses'])
        year = integer(row['tax_year'], 2027)
        if year in result or not isinstance(row['source'], str) or not row['source'].strip():
            fail('invalid rules year or source')
        if date(row['valid_from']) > datetime.date(year, 1, 1) or date(row['valid_to']) < datetime.date(year, 12, 31):
            fail('invalid rules dates')
        for key in ('contribution_cap', 'small_match_election_below'):
            row[key] = number(row[key])
            if row[key] <= 0:
                fail('invalid rule amount')
        integer(row['max_pct'], 1, 100)
        obj(row['filing_statuses'], STATUSES)
        for band in row['filing_statuses'].values():
            obj(band, ['start', 'range'])
            band['start'] = number(band['start'])
            band['range'] = number(band['range'])
            if band['range'] <= 0:
                fail('invalid range')
        result[year] = row
    return result

def household_schema(data: Any, rules: Dict[int, Dict[str, Any]]) -> Dict[str, Any]:
    obj(data, ['tax_year', 'filing_status', 'return_due_date_with_extensions', 'magi_parts', 'people', 'spouse_joint_years', 'stated'])
    year = integer(data['tax_year'], 2027)
    if year not in rules:
        fail('missing rules year')
    status = choice(data['filing_status'], STATUSES)
    data['return_due_date_with_extensions'] = date(data['return_due_date_with_extensions'])
    if data['return_due_date_with_extensions'] <= datetime.date(year, 12, 31):
        fail('invalid due date')
    parts = obj(data['magi_parts'], ['agi', 'pretax_deferrals', 'deductible_ira', 'excluded_911_931_933'])
    for key in parts:
        parts[key] = number(parts[key], allow_negative=(key == 'agi'))
    joint = data['spouse_joint_years']
    if joint is not None:
        if not isinstance(joint, list):
            fail('invalid joint years')
        for y in joint:
            integer(y, 1)
        if len(set(joint)) != len(joint):
            fail('duplicate joint year')
    people = data['people']
    if not isinstance(people, list) or len(people) != (2 if status == 'mfj' else 1):
        fail('invalid people')
    ids = set()
    for p in people:
        obj(p, ['id', 'age_at_year_end', 'full_time_student_months', 'claimed_as_dependent', 'nonresident_alien', 'resident_election', 'contributions', 'distributions', 'destination', 'elect_refundable_credit'])
        ident = p['id']
        if not isinstance(ident, str) or not re.fullmatch(r'[A-Za-z0-9._-]+', ident) or ident == 'household' or ident in ids:
            fail('invalid person id')
        ids.add(ident)
        integer(p['age_at_year_end'], 0, None)
        integer(p['full_time_student_months'], 0, 12)
        for k in ('claimed_as_dependent', 'nonresident_alien', 'resident_election', 'elect_refundable_credit'):
            boolean(p[k])
        for key, code, choices in [('contributions', 'kind', KINDS), ('distributions', 'code', CODES)]:
            if not isinstance(p[key], list):
                fail('invalid transactions')
            for item in p[key]:
                obj(item, ['date', 'amount', code], ['for_tax_year'] if key == 'contributions' else ())
                item['date'] = date(item['date'])
                item['amount'] = number(item['amount'])
                choice(item[code], choices)
                if 'for_tax_year' in item:
                    integer(item['for_tax_year'], 1)
        if p['destination'] is not None:
            dest = obj(p['destination'], ['type', 'accepts_match'])
            choice(dest['type'], DESTINATIONS)
            boolean(dest['accepts_match'])
    stated = obj(data['stated'], ids)
    for entry in stated.values():
        obj(entry, ['eligible', 'qualified_contributions', 'pct', 'match', 'refundable_credit'])
        boolean(entry['eligible'])
        for key in ('qualified_contributions', 'match', 'refundable_credit'):
            entry[key] = number(entry[key])
        entry['pct'] = number(entry['pct'], False)
    return data

def money(d: Decimal) -> str:
    return format(d, '.2f')

def evaluate(data: Dict[str, Any], rule: Dict[str, Any], path: str) -> Dict[str, Any]:
    # Allow for carries when all input amounts are added, plus percentage math.
    amounts: List[Decimal] = []
    def collect(value: Any) -> None:
        if isinstance(value, Decimal):
            amounts.append(value)
        elif isinstance(value, dict):
            for item in value.values():
                collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)
    collect(data)
    collect(rule)
    digits = max((value.adjusted() + 3 for value in amounts), default=1)
    with localcontext() as context:
        context.prec = max(28, digits + len(str(len(amounts))) + 4)
        return _evaluate(data, rule, path)

def _evaluate(data: Dict[str, Any], rule: Dict[str, Any], path: str) -> Dict[str, Any]:
    year = data['tax_year']
    magi = sum(data['magi_parts'].values(), Decimal('0.00'))
    band = rule['filing_statuses'][data['filing_status']]
    findings, outputs = [], []
    for p in data['people']:
        s = data['stated'][p['id']]
        failed = []
        if p['age_at_year_end'] < 18: failed.append('under 18')
        if p['full_time_student_months'] >= 5: failed.append('full-time student')
        if p['claimed_as_dependent']: failed.append('dependent')
        if p['nonresident_alien'] and not p['resident_election']: failed.append('nonresident alien')
        person_ok = not failed
        income_ok = magi < band['start'] + band['range']
        eligible = person_ok and income_ok
        reduction = Fraction(rule['max_pct']) * Fraction(magi - band['start']) / Fraction(band['range'])
        pct = 0 if not eligible else rule['max_pct'] if magi <= band['start'] else max(0, min(rule['max_pct'], rule['max_pct'] - reduction.numerator // reduction.denominator))
        def counts_for_year(c: Dict[str, Any]) -> bool:
            target = c.get('for_tax_year')
            if target is not None:
                if target != year:
                    return False
                if c['kind'] in ('ira', 'roth_ira'):
                    return datetime.date(year, 1, 1) <= c['date'] <= ira_deadline(year)
                return c['date'].year == year
            return c['date'].year == year
        contrib = sum((c['amount'] for c in p['contributions'] if counts_for_year(c)), Decimal('0.00'))
        start, end = datetime.date(year - 2, 1, 1), data['return_due_date_with_extensions']
        def counted(q: Dict[str, Any], spouse: bool = False) -> Decimal:
            # A spouse distribution counts only when the couple filed jointly
            # for both the contribution year and the distribution year. Under
            # mfj the current filing status already proves the contribution
            # year, so it does not need to repeat in spouse_joint_years.
            joint = set(data['spouse_joint_years'] or [])
            if data['filing_status'] == 'mfj':
                joint.add(year)
            return sum((d['amount'] for d in q['distributions'] if d['code'] == 'taxable' and start <= d['date'] <= end and (not spouse or (year in joint and d['date'].year in joint))), Decimal('0.00'))
        dist = counted(p)
        if data['filing_status'] == 'mfj':
            dist += counted(next(q for q in data['people'] if q is not p), True)
        qualified = min(rule['contribution_cap'], max(Decimal('0.00'), contrib - dist))
        match = (qualified * Decimal(pct) / 100).quantize(CENT, rounding=ROUND_HALF_UP) if eligible else Decimal('0.00')
        allowed = Decimal('0.00') < match < rule['small_match_election_below']
        elected = p['elect_refundable_credit'] and allowed
        credit = match if elected else Decimal('0.00')
        def add(check: str, severity: str, message: str, expected: Any, stated: Any) -> None:
            findings.append({'file': path, 'subject': p['id'], 'check': check, 'severity': severity, 'expected': str(expected), 'stated': str(stated), 'message': message})
        def boolstr(v: bool) -> str: return str(v).lower()
        if s['eligible'] != eligible and (not person_ok or eligible):
            add('eligibility', 'error', 'eligibility mismatch' + (': ' + ', '.join(failed) if failed else ''), boolstr(eligible), boolstr(s['eligible']))
        if person_ok and not income_ok and s['eligible']:
            add('magi-and-percentage', 'error', 'income eligibility mismatch', 'false', 'true')
        if s['pct'] != Decimal(pct):
            add('magi-and-percentage', 'error', 'applicable percentage mismatch', pct, format(s['pct'], 'f'))
        if eligible and band['start'] < magi < band['start'] + band['range'] and reduction.denominator != 1:
            unrounded = Fraction(rule['max_pct']) - reduction
            frac = Fraction(qualified) * unrounded / 100
            cents = (2 * frac.numerator * 100 + frac.denominator) // (2 * frac.denominator)
            unrounded_match = Decimal(cents) / 100
            if (s['pct'] != Decimal(pct) and abs(Fraction(s['pct']) - unrounded) <= Fraction(1, 200)) or (qualified > 0 and s['match'] != match and s['match'] == unrounded_match):
                add('magi-and-percentage', 'warning', 'stated pct or match matches unrounded reduction (Notice 2026-48 floors reduction first)', '{}%/{}'.format(pct, money(match)), '{}%/{}'.format(format(s['pct'], 'f'), money(s['match'])))
        if s['qualified_contributions'] != qualified:
            add('qualified-contributions', 'error', 'qualified contributions mismatch', money(qualified), money(s['qualified_contributions']))
        if s['match'] != match:
            add('match-and-destination', 'error', 'match mismatch', money(match), money(s['match']))
        if p['elect_refundable_credit'] and not allowed:
            add('match-and-destination', 'error', 'refundable credit election not allowed', 'false', 'true')
        if s['refundable_credit'] != credit:
            add('match-and-destination', 'error', 'refundable credit mismatch', money(credit), money(s['refundable_credit']))
        if match > 0 and not elected:
            dest = p['destination']
            if dest is None:
                add('match-and-destination', 'error', 'destination missing', 'accepting destination', 'none')
            else:
                if not dest['accepts_match']:
                    add('match-and-destination', 'error', 'destination does not accept match', 'true', 'false')
                if dest['type'] == '401k_roth':
                    add('match-and-destination', 'error', 'Roth 401(k) is not an allowed destination', 'non-Roth destination', dest['type'])
                elif dest['type'] == 'roth_ira':
                    add('match-and-destination', 'warning', 'Roth route not final in Notice 2026-48', 'final route', dest['type'])
        outputs.append({'id': p['id'], 'expected': {'eligible': eligible, 'qualified_contributions': money(qualified), 'pct': pct, 'match': money(match), 'refundable_credit': money(credit)}, 'stated': {'eligible': s['eligible'], 'qualified_contributions': money(s['qualified_contributions']), 'pct': format(s['pct'], 'f'), 'match': money(s['match']), 'refundable_credit': money(s['refundable_credit'])}})
    return {'file': path, 'tax_year': year, 'filing_status': data['filing_status'], 'magi': money(magi), 'people': outputs, 'findings': findings}
