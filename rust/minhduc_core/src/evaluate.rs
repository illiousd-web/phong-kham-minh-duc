use crate::m5::{m5_display_number, m5_rounded_number, m5_strict_upper};
use pyo3::{prelude::*, types::PyDict};

fn eligible(
    row: &Bound<'_, PyAny>,
    definition: &Bound<'_, PyAny>,
    sex: &Bound<'_, PyAny>,
    age: Option<i32>,
) -> PyResult<bool> {
    let normal = row.get_item("normal_value")?;
    let has_normal_value = normal.is_truthy()?;
    let numeric = definition.get_item("result_type")?.eq("number")?;
    if has_normal_value {
        if numeric && m5_strict_upper(&normal)?.is_none() {
            return Ok(false);
        }
    } else if !numeric {
        return Ok(false);
    }
    let target = row.get_item("sex")?;
    if !target.eq("chung")? && !target.eq(sex)? {
        return Ok(false);
    }
    let start = row.get_item("age_from")?.extract::<Option<i32>>()?;
    let end = row.get_item("age_to")?.extract::<Option<i32>>()?;
    Ok(match age {
        Some(months) => start.is_none_or(|lo| months >= lo) && end.is_none_or(|hi| months <= hi),
        None => start.is_none() && end.is_none(),
    })
}

fn numeric_range(
    row: &Bound<'_, PyAny>,
    value: &Bound<'_, PyAny>,
    places: &Bound<'_, PyAny>,
) -> PyResult<(String, &'static str)> {
    let low = row.get_item("lower_value")?;
    let high = row.get_item("upper_value")?;
    let text = match (low.is_none(), high.is_none()) {
        (false, false) => format!(
            "{} – {}",
            m5_display_number(&low, places)?,
            m5_display_number(&high, places)?
        ),
        (false, true) => format!("≥ {}", m5_display_number(&low, places)?),
        (true, _) => format!("≤ {}", m5_display_number(&high, places)?),
    };
    let mut flag = "";
    if value.call_method0("strip")?.is_truthy()? {
        let n = m5_rounded_number(value, places)?;
        if !low.is_none() && n.lt(m5_rounded_number(&low, places)?)? {
            flag = "L";
        }
        if !high.is_none() && n.gt(m5_rounded_number(&high, places)?)? {
            flag = "H";
        }
    }
    Ok((text, flag))
}

#[pyfunction]
pub fn m5_evaluate<'py>(
    definition: &Bound<'py, PyAny>,
    refs: &Bound<'py, PyAny>,
    value: &Bound<'py, PyAny>,
    sex: &Bound<'py, PyAny>,
    age: Option<i32>,
) -> PyResult<Bound<'py, PyDict>> {
    let py = definition.py();
    let mut selected = None;
    let mut exact = false;
    for item in refs.try_iter()? {
        let row = item?;
        if eligible(&row, definition, sex, age)? {
            let matches = row.get_item("sex")?.eq(sex)?;
            if selected.is_none() || (matches && !exact) {
                selected = Some(row);
                exact = matches;
            }
        }
    }
    let result = PyDict::new(py);
    let Some(row) = selected else {
        result.set_item("reference", py.None())?;
        result.set_item("reference_text", "Chưa có khoảng tham chiếu")?;
        result.set_item("flag", "")?;
        return Ok(result);
    };
    let reference = row.call_method0("copy")?;
    for key in ["id", "test_id"] {
        reference.call_method1("pop", (key, py.None()))?;
    }
    result.set_item("reference", reference)?;
    let normal = row.get_item("normal_value")?;
    let places = definition.call_method1("get", ("decimals", 2))?;
    let mut flag = "";
    if !normal.is_truthy()? {
        let (text, status) = numeric_range(&row, value, &places)?;
        result.set_item("reference_text", text)?;
        flag = status;
    } else {
        result.set_item("reference_text", &normal)?;
        if definition.get_item("result_type")?.eq("number")? {
            if let Some(bound) = m5_strict_upper(&normal)? {
                if value.call_method0("strip")?.is_truthy()?
                    && m5_rounded_number(value, &places)?.ge(bound)?
                {
                    flag = "H";
                }
            }
        } else {
            let notes = ("(", "……", "Giờ 1:", "Đoạn trung tính");
            if !normal.call_method1("startswith", (notes,))?.is_truthy()? {
                let trimmed = value.call_method0("strip")?;
                if trimmed.is_truthy()?
                    && !trimmed
                        .call_method0("casefold")?
                        .eq(normal.call_method0("casefold")?)?
                {
                    flag = "Bất thường";
                }
            }
        }
    }
    result.set_item("flag", flag)?;
    Ok(result)
}
