use pyo3::{
    prelude::*,
    types::{PyList, PyString},
};

// Use the running interpreter's Unicode tables, including contextual lowercasing,
// NFD, canonical combining classes and category. Keep Python strings as objects
// so isolated surrogate code points also round-trip without loss.
fn fold_text<'py>(value: &Bound<'py, PyAny>, space: &str) -> PyResult<Bound<'py, PyAny>> {
    let py = value.py();
    let unicode = py.import("unicodedata")?;
    let lower = value
        .call_method0("lower")?
        .call_method1("replace", ("đ", "d"))?;
    let text = unicode.call_method1("normalize", ("NFD", lower))?;
    let combining = unicode.getattr("combining")?;
    let category = unicode.getattr("category")?;
    let separator = PyString::new(py, space);
    let parts = PyList::empty(py);
    let mut pending_space = false;
    for item in text.try_iter()? {
        let item = item?;
        let character = item.downcast::<PyString>()?;
        let invisible_mark = character
            .to_cow()
            .ok()
            .and_then(|s| s.chars().next())
            .is_some_and(
                |ch| matches!(ch, '\u{034f}' | '\u{fe00}'..='\u{fe0f}' | '\u{e0100}'..='\u{e01ef}'),
            );
        if invisible_mark
            || combining.call1((character,))?.extract::<u8>()? != 0
            || category.call1((character,))?.extract::<String>()? == "Cf"
        {
            continue;
        }
        if character.call_method0("isspace")?.is_truthy()? {
            pending_space = !space.is_empty() && !parts.is_empty();
        } else {
            if pending_space {
                parts.append(&separator)?;
                pending_space = false;
            }
            parts.append(character)?;
        }
    }
    PyString::new(py, "").call_method1("join", (parts,))
}

#[pyfunction]
pub fn m6_fold<'py>(value: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    fold_text(value, " ")
}

#[pyfunction]
pub fn m6_norm_strength<'py>(value: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
    fold_text(value, "")?.call_method1("replace", (",", "."))
}
