use pyo3::{exceptions::PyValueError, prelude::*};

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

#[pymodule]
fn _minhduc_core(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(bmi, module)?)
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
