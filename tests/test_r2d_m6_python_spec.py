"""Lock the Python M6 text contract before any native implementation."""
from unicodedata import normalize

import pytest

from app.m6 import allergy_matches, fold, norm_strength


@pytest.mark.parametrize(('value', 'expected'), [
    ('ĐỎ', 'do'),
    ('đỏ', 'do'),
    ('  ThuỐC\tĐỎ\n GIẢ LẬP  ', 'thuoc do gia lap'),
    ('A\u00a0B', 'a b'),
    ('A\u200bB', 'ab'),
    ('A\u200dB', 'ab'),
    ('\ufeffĐỏ', 'do'),
    ('Đ\u0301\u0323', 'd'),
    ('\u0301Đỏ', 'do'),
    ('\u0301', ''),
    ('\u034f', ''),
    ('Amoxi\u00adci\u202ellin\u2060', 'amoxicillin'),
    ('A\ufe0f\U000e0100B', 'ab'),
    ('', ''),
])
def test_fold_unicode_text_contract(value, expected):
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
    ('500\u200bmg', '500mg'), ('', ''), (' \t\n ', ''),
    ('25 µg', '25µg'), ('1,25 ĐV lạ', '1.25dvla'), ('1.25 ĐV lạ', '1.25dvla'),
])
def test_norm_strength_preserves_current_spelling_and_units(value, expected):
    assert norm_strength(value) == expected


@pytest.mark.parametrize('function', [fold, norm_strength])
def test_m6_normalizers_require_text(function):
    with pytest.raises(AttributeError, match='lower'):
        function(None)


@pytest.mark.parametrize('hidden', ['\u200b', '\u200c', '\u200d', '\u00ad', '\u202e', '\u2060',
                                    '\ufeff', '\u034f', '\ufe0f', '\U000e0100'])
def test_allergy_matches_when_invisible_character_is_in_either_name(hidden):
    entered = f'Amoxi{hidden}cillin'
    clean = 'Amoxicillin'
    for recorded, ingredient in [(clean, entered), (entered, clean)]:
        assert allergy_matches(recorded, {'ingredient': ingredient}) == ['amoxicillin']


def test_allergy_keeps_word_boundary_for_non_breaking_space():
    assert allergy_matches('Amoxi cillin', {'ingredient': 'Amoxi\u00a0cillin'}) == ['amoxi cillin']
    assert allergy_matches('Amoxicillin', {'ingredient': 'Amoxi\u00a0cillin'}) == []
