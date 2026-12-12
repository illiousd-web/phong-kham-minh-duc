"""Lock the Python M6 text contract before any native implementation."""
from unicodedata import normalize

import pytest

from app.m6 import allergy_matches, fold, norm_strength


@pytest.mark.parametrize(('value', 'expected'), [
    ('ĐỎ', 'do'),
    ('đỏ', 'do'),
    ('  ThuỐC\tĐỎ\n GIẢ LẬP  ', 'thuoc do gia lap'),
    ('A\u00a0B', 'a b'),
    ('A\u200bB', 'a\u200bb'),
    ('A\u200dB', 'a\u200db'),
    ('\ufeffĐỏ', '\ufeffdo'),
    ('Đ\u0301\u0323', 'd'),
    ('\u0301Đỏ', 'do'),
    ('\u0301', ''),
    ('\u034f', '\u034f'),  # Combining Grapheme Joiner has canonical combining class zero.
    ('', ''),
])
def test_fold_preserves_current_unicode_text_contract(value, expected):
    assert fold(value) == expected


@pytest.mark.parametrize('form', ['NFC', 'NFD'])
def test_allergy_matches_across_vietnamese_normalization_forms(form):
    recorded = normalize('NFC' if form == 'NFD' else 'NFD', 'Thuốc đỏ')
    entered = normalize(form, 'THUỐC ĐỎ')
    assert fold(recorded) == fold(entered) == 'thuoc do'
    assert allergy_matches(recorded, {'ingredient': entered}) == ['thuoc do']


@pytest.mark.parametrize(('value', 'expected'), [
    ('500mg', '500mg'), ('500 mg', '500mg'), ('500 MG', '500mg'),
    ('0,5 g', '0.5g'), ('0.5g', '0.5g'), ('500mg/5ml', '500mg/5ml'),
    ('1.000 mg', '1.000mg'), (' 500\t mg \n', '500mg'), ('500\u00a0mg', '500mg'),
    ('500\u200bmg', '500\u200bmg'), ('', ''), (' \t\n ', ''),
    ('25 µg', '25µg'), ('1,25 ĐV lạ', '1.25dvla'), ('1.25 ĐV lạ', '1.25dvla'),
])
def test_norm_strength_preserves_current_spelling_and_units(value, expected):
    assert norm_strength(value) == expected


@pytest.mark.parametrize('function', [fold, norm_strength])
def test_m6_normalizers_require_text(function):
    with pytest.raises(AttributeError, match='lower'):
        function(None)


def test_current_allergy_match_misses_zero_width_inside_same_ingredient():
    assert fold('Amoxi\u200bcillin') == 'amoxi\u200bcillin'
    assert allergy_matches('Amoxicillin', {'ingredient': 'Amoxicillin'}) == ['amoxicillin']
    assert allergy_matches('Amoxicillin', {'ingredient': 'Amoxi\u200bcillin'}) == []


@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason='U+200B nằm giữa tên Amoxicillin được giữ nguyên nên bỏ sót khớp dị ứng')
def test_allergy_should_match_same_ingredient_with_inserted_zero_width_space():
    assert allergy_matches('Amoxicillin', {'ingredient': 'Amoxi\u200bcillin'}) == ['amoxicillin']
