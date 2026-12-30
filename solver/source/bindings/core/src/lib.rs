use research_cf::{Options, Outcome, TurnstileWidget, Verdict};
use serde_json::{Value, json};
use std::time::Duration;

pub fn solve_json(request: &str) -> Result<String, String> {
  let request: Value = serde_json::from_str(request).map_err(|error| format!("options are not valid JSON: {error}"))?;
  let options = options(&request)?;
  let outcome = research_cf::solve(&options).map_err(|error| error.to_string())?;
  Ok(outcome_json(&outcome).to_string())
}

fn text(request: &Value, key: &str) -> Result<Option<String>, String> {
  match request.get(key) {
    None | Some(Value::Null) => Ok(None),
    Some(Value::String(value)) => Ok(Some(value.clone())),
    Some(_) => Err(format!("{key} must be a string")),
  }
}

fn flag(request: &Value, key: &str) -> Result<bool, String> {
  match request.get(key) {
    None | Some(Value::Null) => Ok(false),
    Some(Value::Bool(value)) => Ok(*value),
    Some(_) => Err(format!("{key} must be a boolean")),
  }
}

fn whole(request: &Value, key: &str) -> Result<Option<u64>, String> {
  match request.get(key) {
    None | Some(Value::Null) => Ok(None),
    Some(value) => value.as_u64().map(Some).ok_or_else(|| format!("{key} must be a non-negative integer")),
  }
}

fn options(request: &Value) -> Result<Options, String> {
  let url = text(request, "url")?.ok_or("url is required")?;
  let mut options = Options::new(url);
  match request.get("wait") {
    None | Some(Value::Null) => {}
    Some(value) => {
      let seconds = value.as_f64().filter(|seconds| seconds.is_finite() && *seconds > 0.0).ok_or("wait must be a positive number of seconds")?;
      options = options.with_wait(Duration::from_secs_f64(seconds));
    }
  }
  if let Some(machine) = text(request, "machine")? {
    options = options.with_machine(machine);
  }
  if let Some(proxy) = text(request, "proxy")? {
    options = options.with_proxy(proxy);
  }
  if let Some(proxy) = text(request, "secondary_proxy")? {
    options = options.with_secondary_proxy(proxy);
  }
  if let Some(flags) = text(request, "v8_flags")? {
    options = options.with_v8_flags(flags);
  }
  let seed = match request.get("seed") {
    Some(Value::String(digits)) => Some(digits.parse::<u64>().map_err(|_| "seed must be a non-negative integer")?),
    _ => whole(request, "seed")?,
  };
  if let Some(seed) = seed {
    options = options.with_seed(seed);
  }
  if let Some(rounds) = whole(request, "rounds")? {
    options = options.with_max_rounds(rounds as usize);
  }
  if let Some(country) = text(request, "country")? {
    options = options.with_country(country);
  }
  if flag(request, "detect_country")? {
    options = options.with_detected_country();
  }
  if flag(request, "clearance_only")? {
    options = options.with_stop_at_clearance();
  }
  let action = text(request, "action")?;
  let cdata = text(request, "cdata")?;
  match text(request, "sitekey")? {
    Some(sitekey) => {
      let mut widget = TurnstileWidget::new(sitekey);
      if let Some(action) = action {
        widget = widget.with_action(action);
      }
      if let Some(cdata) = cdata {
        widget = widget.with_cdata(cdata);
      }
      options = options.with_turnstile_widget(widget);
    }
    None if action.is_some() || cdata.is_some() => return Err("action and cdata need sitekey".into()),
    None if flag(request, "turnstile")? => options = options.with_turnstile(),
    None => {}
  }
  if flag(request, "unsafe_gpu")? {
    options = options.with_unsafe_gpu();
  } else if flag(request, "synthetic")? {
    options = options.with_synthetic_identity();
  }
  Ok(options)
}

fn verdict_code(verdict: Verdict) -> &'static str {
  match verdict {
    Verdict::Unchallenged => "unchallenged",
    Verdict::Passed => "passed",
    Verdict::Escalated => "escalated",
    Verdict::Blocked => "blocked",
    Verdict::Failed => "failed",
    Verdict::NotCleared => "not_cleared",
  }
}

fn pairs(list: &[(String, String)]) -> Vec<Value> {
  list.iter().map(|(name, value)| json!([name, value])).collect()
}

fn outcome_json(outcome: &Outcome) -> Value {
  let fingerprint = &outcome.fingerprint;
  let clearance = &outcome.clearance;
  json!({
    "cleared": outcome.cleared,
    "status": outcome.status,
    "protocol": outcome.protocol,
    "verdict": verdict_code(outcome.verdict),
    "verdict_text": outcome.verdict.to_string(),
    "vendor": outcome.vendor.map(|vendor| vendor.to_string()),
    "elapsed_ms": (outcome.elapsed.as_secs_f64() * 1000.0).round() as u64,
    "url": clearance.url,
    "body": outcome.body,
    "response_headers": pairs(&outcome.response_headers),
    "host": clearance.host,
    "cookies": clearance.cookies.iter().map(|(name, value)| json!({ "name": name, "value": value })).collect::<Vec<_>>(),
    "cookie_header": clearance.cookie_header(),
    "headers": pairs(&clearance.headers),
    "user_agent": clearance.user_agent,
    "exit_address": clearance.exit_address,
    "exit": outcome.exit.as_ref().map(|exit| json!({ "address": exit.address, "country": exit.country, "colo": exit.colo })),
    "seed": outcome.state.seed.to_string(),
    "fingerprint": {
      "machine": fingerprint.machine,
      "platform": fingerprint.platform,
      "chrome": fingerprint.chrome,
      "gpu": fingerprint.gpu,
      "cores": fingerprint.cores,
      "memory_gb": fingerprint.memory,
      "screen": { "width": fingerprint.screen.0, "height": fingerprint.screen.1 },
      "device_pixel_ratio": fingerprint.device_pixel_ratio,
      "tls": fingerprint.tls,
    },
    "turnstile": outcome.turnstile,
  })
}
