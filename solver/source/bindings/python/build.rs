fn main() {
  if std::env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("linux") {
    println!("cargo:rustc-cdylib-link-arg=-Wl,-wrap,_ZN6icu_788TimeZone13createDefaultEv");
  }
}
