use napi::{Error, Result};
use napi_derive::napi;

#[napi]
pub async fn solve(request: String) -> Result<String> {
  let (sender, receiver) = tokio::sync::oneshot::channel();
  std::thread::Builder::new()
    .name("solve".into())
    .spawn(move || {
      let _ = sender.send(solver_bindings_core::solve_json(&request));
    })
    .map_err(|error| Error::from_reason(format!("spawn solve thread: {error}")))?;
  let result = receiver.await.map_err(|_| Error::from_reason("solve thread exited without a result"))?;
  result.map_err(Error::from_reason)
}
