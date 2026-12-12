"""Khóa hợp đồng Python M5 trước khi chạy đối chiếu native."""
from decimal import Decimal, localcontext

import pytest

from app.m5 import display_number, number, rounded_number, strict_upper


@pytest.mark.parametrize(('value', 'expected'), [
    ('4,5', '4.5'), ('4.5', '4.5'), ('  4,50\t', '4.50'), ('-4,5', '-4.5'),
    ('0', '0'), ('-0', '-0'), ('1e3', '1E+3'), ('1e-50', '1E-50'),
    ('1000000000000000', '1000000000000000'),
])
def test_number_preserves_decimal_value_scale_and_signed_zero(value, expected):
    assert number(value).as_tuple() == Decimal(expected).as_tuple()


@pytest.mark.parametrize('value', [
    '', '   ', None, 'chữ', 'NaN', 'Infinity', '-Infinity', '1e-51', '1000000000000001', '1e100',
])
def test_number_rejects_invalid_nonfinite_or_out_of_range_values(value):
    with pytest.raises(ValueError, match='Cần nhập số hữu hạn, dùng dấu phẩy hoặc chấm thập phân'):
        number(value)


@pytest.mark.parametrize(('value', 'places', 'rounded', 'display'), [
    ('2.5', 0, '3', '3'), ('2.25', 1, '2.3', '2,3'), ('2.125', 2, '2.13', '2,13'),
    ('-2.5', 0, '-3', '-3'), ('-2.25', 1, '-2.3', '-2,3'), ('-2.125', 2, '-2.13', '-2,13'),
    ('2.1249', 2, '2.12', '2,12'), ('2.1251', 2, '2.13', '2,13'),
    ('0', 2, '0.00', '0,00'), ('-0', 2, '0.00', '0,00'), ('-0.004', 2, '0.00', '0,00'),
    (' 1e3 ', 2, '1000.00', '1000,00'), (' 4,5 ', 3, '4.500', '4,500'),
    ('0.123456785', 8, '0.12345679', '0,12345679'),
])
def test_round_and_display_use_decimal_half_up(value, places, rounded, display):
    assert rounded_number(value, places).as_tuple() == Decimal(rounded).as_tuple()
    assert display_number(value, places) == display


@pytest.mark.parametrize('function', [rounded_number, display_number])
@pytest.mark.parametrize('value', ['', 'NaN', 'Infinity'])
def test_round_and_display_keep_number_validation(function, value):
    with pytest.raises(ValueError, match='Cần nhập số hữu hạn'):
        function(value, 2)


@pytest.mark.parametrize(('value', 'expected'), [
    ('<4', '4'), ('<4.5', '4.5'), ('<4,5', '4.5'), ('  < 4,50 \t', '4.50'),
    ('<0', '0'), ('<1000000000000000', '1000000000000000'),
])
def test_strict_upper_extracts_bound_without_rounding(value, expected):
    assert strict_upper(value).as_tuple() == Decimal(expected).as_tuple()


def test_strict_upper_bound_is_exact_at_equality():
    bound = strict_upper('<4,5')
    assert number('4,499') < bound
    assert number('4,5') == bound
    assert number('4,501') > bound


@pytest.mark.parametrize('value', ['≤4,5', '<=4.5', '', '   ', 'chữ', '<x', '<-4.5', '<1e3'])
def test_strict_upper_only_recognizes_less_than_literal(value):
    assert strict_upper(value) is None


def test_strict_upper_none_is_not_text():
    with pytest.raises(AttributeError, match='strip'):
        strict_upper(None)


def test_strict_upper_propagates_number_error_for_large_bound():
    with pytest.raises(ValueError, match='Cần nhập số hữu hạn'):
        strict_upper('<1000000000000001')


@pytest.mark.parametrize(('function', 'text'), [
    (number, '1000000000000000.00000000000001'),
    (number, '-1000000000000000.00000000000001'),
    (strict_upper, '<1000000000000000.00000000000001'),
])
def test_current_m5_bound_uses_context_rounded_magnitude(function, text):
    with localcontext(prec=28):
        assert function(text) == Decimal(text.removeprefix('<'))


@pytest.mark.xfail(strict=True, raises=pytest.fail.Exception,
                   reason='abs(Decimal) làm tròn khi kiểm giới hạn 1e15 ở độ chính xác 28')
def test_number_should_reject_exact_magnitude_over_limit():
    with localcontext(prec=28):
        with pytest.raises(ValueError, match='Cần nhập số hữu hạn'):
            number('1000000000000000.00000000000001')
