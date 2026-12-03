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

/// Take the normalized centimetre and kilogram strings from Mẫu 03.
#[pyfunction]
fn bmi(height_cm: &str, weight_kg: &str) -> PyResult<String> {
    let (Some(height), Some(weight)) = (hundredths(height_cm), hundredths(weight_kg)) else {
        return Err(PyValueError::new_err(
            "Chiều cao hoặc cân nặng không hợp lệ",
        ));
    };

    // Height in metres is height / 10_000, weight in kg is weight / 100.
    // Scale BMI by 10, then round the positive quotient half up by its remainder.
    let numerator = weight * 10_000_000;
    let denominator = height * height;
    let tenths = numerator / denominator + u64::from(2 * (numerator % denominator) >= denominator);

    Ok(format!("{}.{}", tenths / 10, tenths % 10))
}

#[pymodule]
fn _minhduc_core(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(bmi, module)?)
}
