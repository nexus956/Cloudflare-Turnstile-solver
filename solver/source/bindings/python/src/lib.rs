use pyo3::exceptions::PyRuntimeError;
use pyo3::prelude::*;

#[pyfunction]
fn solve(py: Python<'_>, request: String) -> PyResult<String> {
  py.detach(|| solver_bindings_core::solve_json(&request)).map_err(PyRuntimeError::new_err)
}

#[pymodule]
fn _native(module: &Bound<'_, PyModule>) -> PyResult<()> {
  module.add_function(wrap_pyfunction!(solve, module)?)?;
  Ok(())
}
