from decimal import Decimal, Inexact, Rounded, localcontext

import pytest

from app import m5

NUMBER = {'result_type': 'number', 'decimals': 2}


def ref(low='1', high='5', normal='', sex='chung', start=None, end=None):
    return dict(id=7, test_id=9, lower_value=low, upper_value=high, normal_value=normal,
                sex=sex, age_from=start, age_to=end)


def check(value, row):
    return m5.evaluate(NUMBER, [row], value, 'Nữ', 12)


@pytest.mark.parametrize(('value', 'flag'), [
    ('1', ''), ('3', ''), ('5', ''), ('0.994', 'L'), ('5.004', ''), ('5.005', 'H'),
    ('-1', 'L'), ('', ''), ('  ', ''), ('5.004999999999999999999999999999999999999', ''),
    ('1000000000000000', 'H'), ('٣', ''), ('３', ''),
])
def test_numeric_bounds(value, flag):
    row = ref()
    assert check(value, row) == {
        'reference': {k: v for k, v in row.items() if k not in ('id', 'test_id')},
        'reference_text': '1,00 – 5,00', 'flag': flag,
    }


@pytest.mark.parametrize(('row', 'value', 'text', 'flag'), [
    (ref('-2', None), '-2.005', '≥ -2,00', 'L'),
    (ref(None, '2'), '2', '≤ 2,00', ''),
    (ref(None, None, '< 5,0'), '5', '< 5,0', 'H'),
    (ref(None, None, '< 5,0'), '4.994', '< 5,0', ''),
    (ref(None, None, '< 5,0'), '4.995', '< 5,0', 'H'),
])
def test_one_sided_bounds(row, value, text, flag):
    result = check(value, row)
    assert (result['reference_text'], result['flag']) == (text, flag)


@pytest.mark.parametrize(('value', 'error'), [
    (None, AttributeError), ('abc', ValueError), ('1e-51', ValueError),
    ('1000000000000000.00000000000001', ValueError),
])
def test_invalid_measurement(value, error):
    with pytest.raises(error):
        check(value, ref())


def test_invalid_reference():
    with pytest.raises(ValueError):
        m5.Reference(lower_value='6', upper_value='3')
    with pytest.raises(ValueError):
        check('3', ref(None, None))
    assert check('3', ref(None, None, '≤5'))['reference'] is None


@pytest.mark.parametrize(('age', 'sex', 'flag'), [
    (11, 'Nữ', ''), (12, 'Nữ', 'L'), (24, 'Nữ', 'L'), (25, 'Nữ', ''),
    (12, 'Nam', ''), (None, 'Nữ', ''),
])
def test_reference_priority(age, sex, flag):
    rows = [ref(), ref('4', '6', sex='Nữ', start=12, end=24)]
    result = m5.evaluate(NUMBER, rows, '3', sex, age)
    assert result['flag'] == flag
    assert result['reference']['sex'] == ('Nữ' if flag else 'chung')


@pytest.mark.parametrize(('normal', 'value', 'flag'), [
    ('Âm tính', ' ÂM TÍNH ', ''), ('Âm tính', 'Dương tính', 'Bất thường'),
    ('(ghi chú)', 'khác', ''), ('Giờ 1: 5', 'khác', ''), ('……', 'khác', ''),
    ('Đoạn trung tính', 'khác', ''), ('Âm tính', '', ''),
])
def test_qualitative(normal, value, flag):
    row = ref(None, None, normal)
    assert m5.evaluate({'result_type': 'choice'}, [row], value, None, None)['flag'] == flag


@pytest.mark.parametrize('space', ['\u00a0', '\u2003', '\u3000'])
@pytest.mark.parametrize('digit', ['٣', '３'])
def test_unicode_numbers(space, digit):
    text = space + digit + space
    assert m5.number(text) == Decimal(3)
    assert m5.rounded_number(text, 2).as_tuple() == Decimal('3.00').as_tuple()
    assert m5.display_number(text, 2) == '3,00'
    assert m5.strict_upper('<' + text) is None
    assert m5.strict_upper('<' + space + '3') == Decimal(3)
    assert check(text, ref(None, '2'))['flag'] == 'H'
    with pytest.raises(ValueError):
        check(digit + space + digit, ref())


def test_decimal_limits_and_existing_flags():
    with localcontext(Emin=-12, Emax=12) as ctx:
        ctx.flags[Rounded] = ctx.flags[Inexact] = True
        assert check('1e-12', ref())['flag'] == 'L'
        assert check('1e12', ref())['flag'] == 'H'
        assert ctx.flags[Rounded] and ctx.flags[Inexact]
