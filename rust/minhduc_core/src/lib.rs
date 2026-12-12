mod evaluate;
mod m5;

use pyo3::{
    exceptions::PyValueError,
    prelude::*,
    types::{PyInt, PySlice, PyString},
};

mod m6_text;

fn hundredths(value: &str) -> Option<u64> {
    let (whole, fraction) = value.split_once('.').unwrap_or((value, ""));
    let whole = u64::from(whole.parse::<u32>().ok()?);
    let fraction = match fraction.as_bytes() {
        [] => 0,
        [tens @ b'0'..=b'9'] => u64::from(tens - b'0') * 10,
        [tens @ b'0'..=b'9', ones @ b'0'..=b'9'] => {
            u64::from(tens - b'0') * 10 + u64::from(ones - b'0')
        }
        _ => return None,
    };
    let scaled = whole * 100 + fraction;
    (1..=99_900).contains(&scaled).then_some(scaled)
}

/// BMI text with one decimal, or `None` when a measurement is outside the contract.
fn bmi_text(height_cm: &str, weight_kg: &str) -> Option<String> {
    let (Some(height), Some(weight)) = (hundredths(height_cm), hundredths(weight_kg)) else {
        return None;
    };

    // Height in metres is height / 10_000, weight in kg is weight / 100.
    // Scale BMI by 10, then round the positive quotient half up by its remainder.
    let numerator = weight * 10_000_000;
    let denominator = height * height;
    let tenths = numerator / denominator + u64::from(2 * (numerator % denominator) >= denominator);

    Some(format!("{}.{}", tenths / 10, tenths % 10))
}

/// Take the normalized centimetre and kilogram strings from Mẫu 03.
#[pyfunction]
fn bmi(height_cm: &str, weight_kg: &str) -> PyResult<String> {
    bmi_text(height_cm, weight_kg)
        .ok_or_else(|| PyValueError::new_err("Chiều cao hoặc cân nặng không hợp lệ"))
}

fn decimal_field(py: Python<'_>, text: &str, width: usize) -> PyResult<bool> {
    if text.is_ascii() {
        return Ok(text.len() == width && text.bytes().all(|byte| byte.is_ascii_digit()));
    }
    // Python regex \d and str.isdecimal use the same Unicode decimal table.
    Ok(text.chars().count() == width
        && PyString::new(py, text)
            .call_method0("isdecimal")?
            .is_truthy()?)
}

/// Format the prefix of the text already normalized by Python's local_day.
#[pyfunction]
fn show_day<'py>(text: &Bound<'py, PyString>) -> PyResult<Bound<'py, PyString>> {
    let py = text.py();
    let prefix = text
        .as_any()
        .get_item(PySlice::new(py, 0, 10, 1))?
        .downcast_into::<PyString>()?;
    if prefix.is_empty()? {
        return Ok(PyString::new(py, "—"));
    }
    // An isolated surrogate within the prefix cannot match a decimal field.
    // A surrogate after a matching prefix is irrelevant to the Python regex.
    let Ok(prefix) = prefix.to_cow() else {
        return Ok(text.clone());
    };
    let mut fields = prefix.splitn(3, '-');
    let (Some(year), Some(month), Some(day)) = (fields.next(), fields.next(), fields.next()) else {
        return Ok(text.clone());
    };
    if decimal_field(py, year, 4)? && decimal_field(py, month, 2)? && decimal_field(py, day, 2)? {
        Ok(PyString::new(py, &format!("{day}/{month}/{year}")))
    } else {
        Ok(text.clone())
    }
}

fn day_format_error() -> PyErr {
    PyValueError::new_err("Ngày phải theo dạng ngày/tháng/năm, ví dụ 05/12/2026")
}

fn date_component(py: Python<'_>, field: &str) -> PyResult<u16> {
    // Converting a validated decimal field through CPython accepts the same Unicode digits as int().
    py.get_type::<PyInt>().call1((field,))?.extract()
}

#[pyfunction]
fn parse_day(text: &Bound<'_, PyString>) -> PyResult<Option<String>> {
    let py = text.py();
    let text = text.to_cow().map_err(|_| day_format_error())?;
    if text.is_empty() {
        return Ok(None);
    }
    let mut fields = text.splitn(3, ['/', '.', '-']);
    let (Some(first), Some(middle), Some(last)) = (fields.next(), fields.next(), fields.next())
    else {
        return Err(day_format_error());
    };
    let short = |s| -> PyResult<bool> { Ok(decimal_field(py, s, 1)? || decimal_field(py, s, 2)?) };
    let (year, month, day) = if short(first)? && short(middle)? && decimal_field(py, last, 4)? {
        (last, middle, first)
    } else if !text.contains(['/', '.'])
        && decimal_field(py, first, 4)?
        && decimal_field(py, middle, 2)?
        && decimal_field(py, last, 2)?
    {
        (first, middle, last)
    } else {
        return Err(day_format_error());
    };
    let year = date_component(py, year)?;
    let month = date_component(py, month)?;
    let day = date_component(py, day)?;
    if year == 0 {
        return Err(PyValueError::new_err("year 0 is out of range"));
    }
    let last_day = match month {
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        4 | 6 | 9 | 11 => 30,
        2 => {
            28 + u16::from(
                year.is_multiple_of(4) && (!year.is_multiple_of(100) || year.is_multiple_of(400)),
            )
        }
        _ => return Err(PyValueError::new_err("month must be in 1..12")),
    };
    if !(1..=last_day).contains(&day) {
        return Err(PyValueError::new_err("day is out of range for month"));
    }
    Ok(Some(format!("{year:04}-{month:02}-{day:02}")))
}

#[pyfunction]
fn m5_age_at(born: (i32, i32, i32), day: (i32, i32, i32)) -> i32 {
    (day.0 - born.0) * 12 + day.1 - born.1 - i32::from(day.2 < born.2)
}

/// Take two dates already resolved by Python, using Vietnam's calendar day.
#[pyfunction]
fn months_old(born: &Bound<'_, PyAny>, today: &Bound<'_, PyAny>) -> PyResult<i32> {
    let fields = |date: &Bound<'_, PyAny>| -> PyResult<(i32, i32, i32)> {
        Ok((
            date.getattr("year")?.extract()?,
            date.getattr("month")?.extract()?,
            date.getattr("day")?.extract()?,
        ))
    };
    Ok(m5_age_at(fields(born)?, fields(today)?))
}

#[pyfunction]
fn mau03_age_at(born: (i32, i32, i32), exam: (i32, i32, i32)) -> i32 {
    exam.0 - born.0 - i32::from((exam.1, exam.2) < (born.1, born.2))
}

#[pymodule]
fn _minhduc_core(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(bmi, module)?)?;
    module.add_function(wrap_pyfunction!(m6_text::m6_fold, module)?)?;
    module.add_function(wrap_pyfunction!(m6_text::m6_norm_strength, module)?)?;
    module.add_function(wrap_pyfunction!(show_day, module)?)?;
    module.add_function(wrap_pyfunction!(parse_day, module)?)?;
    module.add_function(wrap_pyfunction!(m5_age_at, module)?)?;
    module.add_function(wrap_pyfunction!(months_old, module)?)?;
    module.add_function(wrap_pyfunction!(mau03_age_at, module)?)?;
    module.add_function(wrap_pyfunction!(evaluate::m5_evaluate, module)?)?;
    module.add_function(wrap_pyfunction!(m5::m5_number, module)?)?;
    module.add_function(wrap_pyfunction!(m5::m5_rounded_number, module)?)?;
    module.add_function(wrap_pyfunction!(m5::m5_display_number, module)?)?;
    module.add_function(wrap_pyfunction!(m5::m5_strict_upper, module)?)
}

#[cfg(test)]
mod tests {
    use super::{bmi_text, hundredths};

    #[test]
    fn hundredths_accepts_normalized_measurements_in_range() {
        assert_eq!(hundredths("0.01"), Some(1));
        assert_eq!(hundredths("160"), Some(16_000));
        assert_eq!(hundredths("160.5"), Some(16_050));
        assert_eq!(hundredths("160.05"), Some(16_005));
        assert_eq!(hundredths("999.00"), Some(99_900));
    }

    #[test]
    fn hundredths_rejects_values_outside_the_contract() {
        let rejected = [
            "",
            ".",
            ".5",
            "0",
            "0.00",
            "999.01",
            "1000",
            "4294967296",
            "160.123",
            "160.5a",
            "-1",
            "1e3",
            "NaN",
            "160,5",
            " 160",
            "160 ",
            "１６０",
        ];
        for value in rejected {
            assert_eq!(hundredths(value), None, "{value:?}");
        }
    }

    #[test]
    fn bmi_matches_python_decimal_half_up() {
        // Expected values come from Decimal(...).quantize(Decimal("0.1"), ROUND_HALF_UP).
        let cases = [
            ("200", "80.2", "20.1"),
            ("200", "80.19", "20.0"),
            ("200", "80.21", "20.1"),
            ("199.99", "80.20", "20.1"),
            ("160", "56", "21.9"),
            ("170.5", "65.25", "22.4"),
            ("100", "10", "10.0"),
            ("400", "0.8", "0.1"),
            ("999", "0.01", "0.0"),
            ("999.00", "999.00", "10.0"),
            ("0.01", "999", "99900000000.0"),
        ];
        for (height, weight, expected) in cases {
            assert_eq!(
                bmi_text(height, weight).as_deref(),
                Some(expected),
                "{height} {weight}"
            );
        }
    }

    #[test]
    fn bmi_rejects_when_either_measurement_is_invalid() {
        assert_eq!(bmi_text("0", "56"), None);
        assert_eq!(bmi_text("160", "0"), None);
        assert_eq!(bmi_text("160", "1000"), None);
    }
}
