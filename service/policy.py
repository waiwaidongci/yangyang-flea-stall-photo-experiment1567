"""Assign a photo confirmation flow using reserved buckets and exposure conservation."""
from hashlib import blake2s
from math import sqrt


OUT_OF = 10_000


def _text(body, key):
    value = body.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > 128 or '\x00' in value:
        raise ValueError(f'invalid {key}')
    return value.strip()


def _integer(body, key, minimum, maximum):
    value = body.get(key)
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f'invalid {key}')
    return value


def _metrics(raw):
    if not isinstance(raw, dict):
        raise ValueError('arm metrics must be an object')
    exposures = _integer(raw, 'exposures', 0, 10**9)
    return {
        'exposures': exposures,
        'resubmits': _integer(raw, 'resubmits', 0, exposures),
        'completion': _integer(raw, 'completion', 0, 10**12),
    }


def validate(row):
    key = _text(row, 'id')
    if key != row['id']:
        raise ValueError('id must be canonical')
    start = _integer(row, 'first_bucket', 0, OUT_OF - 1)
    end = _integer(row, 'after_bucket', 1, OUT_OF)
    if start >= end:
        raise ValueError('assignment bucket interval is empty')
    return {
        'id': key,
        'mutex': _text(row, 'mutex'),
        'market': _text(row, 'market'),
        'treatment_bps': _integer(row, 'treatment_bps', 100, 9900),
        'limit_resubmits_bps': _integer(row, 'limit_resubmits_bps', 1, 5000),
        'min_observations': _integer(row, 'min_observations', 20, 100_000),
        'first_bucket': start,
        'after_bucket': end,
        'control_metrics': _metrics(row.get('control_metrics')),
        'treatment_metrics': _metrics(row.get('treatment_metrics')),
    }


def query(body):
    return {
        'participant': _text(body, 'participant'),
        'market': _text(body, 'market'),
        'mutex': _text(body, 'mutex'),
        'at': _integer(body, 'at', 0, 10**12),
        'max_age': _integer(body, 'max_age', 1, 86_400),
    }


def _bucket(*values):
    digest = blake2s('\x00'.join(values).encode('utf-8'), digest_size=8).digest()
    return int.from_bytes(digest, 'big') % OUT_OF


def _window_evidence(row, at):
    control = row['control_metrics']
    treatment = row['treatment_metrics']
    total = control['exposures'] + treatment['exposures']
    evidence = {
        'control_exposures': control['exposures'],
        'treatment_exposures': treatment['exposures'],
        'exposures_needed': max(0, row['min_observations'] - total),
        'target_treatment_bps': row['treatment_bps'],
        'resubmission_ceiling_bps': row['limit_resubmits_bps'],
    }
    if control['completion'] != treatment['completion']:
        evidence['window_end_skew'] = treatment['completion'] - control['completion']
        return evidence
    evidence['window_end'] = treatment['completion']
    evidence['window_age'] = at - treatment['completion']
    if total:
        evidence['observed_treatment_bps'] = round(OUT_OF * treatment['exposures'] / total, 2)
        evidence['missing_treatment_exposures'] = round(total * row['treatment_bps'] / OUT_OF - treatment['exposures'], 2)
    if treatment['exposures']:
        evidence['resubmission_bps'] = round(OUT_OF * treatment['resubmits'] / treatment['exposures'], 2)
    return evidence


def _guard(row, request):
    control, treatment = row['control_metrics'], row['treatment_metrics']
    if control['completion'] != treatment['completion']:
        return 'unaligned_reporting_windows', None
    age = request['at'] - control['completion']
    if not 0 <= age <= request['max_age']:
        return 'guard_window_unavailable', None
    sample = control['exposures'] + treatment['exposures']
    if sample < row['min_observations']:
        return 'guard_window_small', None
    fraction = row['treatment_bps'] / OUT_OF
    expected = sample * fraction
    deviation = abs(treatment['exposures'] - expected) / sqrt(sample * fraction * (1 - fraction))
    if deviation > 4:
        return 'exposure_allocation_drift', round(deviation, 4)
    if treatment['resubmits'] * OUT_OF > treatment['exposures'] * row['limit_resubmits_bps']:
        return 'photo_resubmission_regression', round(deviation, 4)
    return 'guard_open', round(deviation, 4)


def decide(rows, request):
    participant = request['participant']
    mutex = request['mutex']
    market = request['market']
    bucket = _bucket('audience', market, mutex, participant)
    result = {'used': [], 'confirmation_layout': 'side-by-side', 'audience_bucket': bucket}
    contenders = [row for row in rows if row['mutex'] == mutex and row['market'] == market
                  and row['first_bucket'] <= bucket < row['after_bucket']]
    if len(contenders) != 1:
        result['delivery_reason'] = 'mutex_overlap' if contenders else 'outside_rollout'
        result['used'] = sorted(row['id'] for row in contenders)
        if contenders:
            result['conflicting_span'] = [
                max(row['first_bucket'] for row in contenders),
                min(row['after_bucket'] for row in contenders),
            ]
        return result
    row = contenders[0]
    reason, deviation = _guard(row, request)
    variant_bucket = _bucket('variant', market, mutex, row['id'], participant)
    result.update({
        'used': [row['id']], 'delivery_reason': reason, 'variant_bucket': variant_bucket,
        'allocation_deviation': deviation,
        'window_evidence': _window_evidence(row, request['at']),
    })
    if reason == 'guard_open' and variant_bucket < row['treatment_bps']:
        result['confirmation_layout'] = 'overlay-compare'
    return result
