use pyo3::{
    exceptions::PyValueError,
    prelude::*,
    types::{PyInt, PyModule, PyString},
};

const NUMBER_ERROR: &str = "Cần nhập số hữu hạn, dùng dấu phẩy hoặc chấm thập phân";

struct Coefficient {
    negative: bool,
    digits: Vec<u8>,
    exponent: i64,
}

impl Coefficient {
    fn valid(&self) -> bool {
        if self.exponent < -50 {
            return false;
        }
        if self.digits == [0] {
            return true;
        }
        // Decimal emits a coefficient without leading zeroes. Compare its
        // magnitude to 10^15 without applying the active Decimal context.
        let width = self.digits.len() as i128 + i128::from(self.exponent);
        width < 16
            || (width == 16 && self.digits[0] == 1 && self.digits[1..].iter().all(|&d| d == 0))
    }

    fn fixed(&self, places: usize) -> String {
        if self.digits == [0] {
            return fixed_text(0, places, false);
        }
        let keep = self.digits.len() as i64 + self.exponent + places as i64;
        let units = if keep < 0 {
            0
        } else {
            let keep = keep as usize;
            let mut units = self
                .digits
                .iter()
                .copied()
                .take(keep)
                .fold(0_u128, |value, digit| value * 10 + u128::from(digit));
            for _ in self.digits.len()..keep {
                units *= 10;
            }
            // ROUND_HALF_UP rounds ties away from zero for both signs.
            units + u128::from(self.digits.get(keep).is_some_and(|&digit| digit >= 5))
        };
        fixed_text(units, places, self.negative)
    }
}

fn fixed_text(units: u128, places: usize, negative: bool) -> String {
    let sign = if negative && units != 0 { "-" } else { "" };
    if places == 0 {
        return format!("{sign}{units}");
    }
    let digits = format!("{units:0width$}", width = places + 1);
    let (whole, fractional) = digits.split_at(digits.len() - places);
    format!("{sign}{whole}.{fractional}")
}

fn parse<'py>(
    value: &Bound<'py, PyAny>,
    decimal: &Bound<'py, PyModule>,
) -> PyResult<(Bound<'py, PyAny>, Coefficient)> {
    let attempt = (|| -> PyResult<_> {
        let normalized = value
            .str()?
            .call_method0("strip")?
            .call_method1("replace", (",", "."))?;
        decimal.getattr("Decimal")?.call1((normalized,))
    })();
    let value = match attempt {
        Err(error)
            if error.is_instance_of::<PyValueError>(value.py())
                || error.matches(value.py(), decimal.getattr("InvalidOperation")?)? =>
        {
            return Err(PyValueError::new_err(NUMBER_ERROR));
        }
        other => other?,
    };
    if !value.call_method0("is_finite")?.is_truthy()? {
        return Err(PyValueError::new_err(NUMBER_ERROR));
    }
    let (sign, digits, exponent): (u8, Vec<u8>, i64) = value.call_method0("as_tuple")?.extract()?;
    let coefficient = Coefficient {
        negative: sign != 0,
        digits,
        exponent,
    };
    if !coefficient.valid() {
        return Err(PyValueError::new_err(NUMBER_ERROR));
    }
    Ok((value, coefficient))
}

fn standard_places(
    places: &Bound<'_, PyAny>,
    context: &Bound<'_, PyAny>,
    decimal: &Bound<'_, PyModule>,
) -> PyResult<Option<usize>> {
    if !places.is_exact_instance_of::<PyInt>() {
        return Ok(None);
    }
    let Ok(places) = places.extract::<usize>() else {
        return Ok(None);
    };
    if places > 8
        || context.getattr("prec")?.extract::<u32>()? != 28
        || context.getattr("Emin")?.extract::<i64>()? != -999_999
        || context.getattr("Emax")?.extract::<i64>()? != 999_999
        || context.getattr("clamp")?.is_truthy()?
    {
        return Ok(None);
    }
    let traps = context.getattr("traps")?;
    for name in ["Inexact", "Rounded"] {
        if traps.get_item(decimal.getattr(name)?)?.is_truthy()? {
            return Ok(None);
        }
    }
    Ok(Some(places))
}

enum Rounded<'py> {
    Fixed(String),
    Decimal(Bound<'py, PyAny>),
}

fn round<'py>(
    value: &Bound<'py, PyAny>,
    places: &Bound<'py, PyAny>,
    decimal: &Bound<'py, PyModule>,
) -> PyResult<Rounded<'py>> {
    let (value, coefficient) = parse(value, decimal)?;
    let context = decimal.call_method0("getcontext")?;
    if let Some(places) = standard_places(places, &context, decimal)? {
        return Ok(Rounded::Fixed(coefficient.fixed(places)));
    }

    // Preserve the Python helper's behavior for non-M5 scales and custom
    // contexts, using a copy so the shadow call cannot alter Python's flags.
    let context = context.call_method0("copy")?;
    let one = decimal.getattr("Decimal")?.call1((1,))?;
    let quantum = context.call_method1("scaleb", (one, places.neg()?))?;
    context.setattr("rounding", decimal.getattr("ROUND_HALF_UP")?)?;
    let rounded = context.call_method1("quantize", (value, quantum))?;
    if rounded.call_method0("is_zero")?.is_truthy()? {
        return Ok(Rounded::Decimal(rounded.call_method0("copy_abs")?));
    }
    Ok(Rounded::Decimal(rounded))
}

#[pyfunction]
pub fn m5_number<'py>(value: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    let decimal = value.py().import("decimal")?;
    parse(value, &decimal).map(|(value, _)| value)
}

#[pyfunction]
pub fn m5_rounded_number<'py>(
    value: &Bound<'py, PyAny>,
    places: &Bound<'py, PyAny>,
) -> PyResult<Bound<'py, PyAny>> {
    let decimal = value.py().import("decimal")?;
    match round(value, places, &decimal)? {
        Rounded::Fixed(text) => decimal.getattr("Decimal")?.call1((text,)),
        Rounded::Decimal(value) => Ok(value),
    }
}

#[pyfunction]
pub fn m5_display_number<'py>(
    value: &Bound<'py, PyAny>,
    places: &Bound<'py, PyAny>,
) -> PyResult<String> {
    let decimal = value.py().import("decimal")?;
    let text = match round(value, places, &decimal)? {
        Rounded::Fixed(text) => text,
        Rounded::Decimal(value) => {
            let places = places.str()?;
            value
                .call_method1("__format__", (format!(".{}f", places.to_cow()?),))?
                .extract()?
        }
    };
    Ok(text.replace('.', ","))
}

#[pyfunction]
pub fn m5_strict_upper<'py>(value: &Bound<'py, PyAny>) -> PyResult<Option<Bound<'py, PyAny>>> {
    let stripped = value.call_method0("strip")?.downcast_into::<PyString>()?;
    let Ok(text) = stripped.to_cow() else {
        return Ok(None);
    };
    let Some(text) = text.strip_prefix('<') else {
        return Ok(None);
    };
    let text = PyString::new(value.py(), text)
        .call_method0("lstrip")?
        .downcast_into::<PyString>()?;
    let text_value = text.to_cow()?;
    let digits = |text: &str| !text.is_empty() && text.bytes().all(|byte| byte.is_ascii_digit());
    let valid = match text_value.split_once(['.', ',']) {
        Some((whole, fractional)) => digits(whole) && digits(fractional),
        None => digits(&text_value),
    };
    if valid {
        m5_number(text.as_any()).map(Some)
    } else {
        Ok(None)
    }
}
