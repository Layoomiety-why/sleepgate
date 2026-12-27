use sha2::{Digest, Sha256};
use std::{env, fs, process::Command};
fn main() {
    let mut inputs: Vec<String> = [
        "Cargo.toml",
        "Cargo.lock",
        "build.rs",
        "icon.ico",
        "app.rc",
        "app.manifest",
    ]
    .into_iter()
    .map(str::to_owned)
    .collect();
    println!("cargo:rerun-if-changed=src");
    for path in fs::read_dir("src").unwrap() {
        let p = path.unwrap().path();
        if p.extension().is_some_and(|ext| ext == "rs") {
            inputs.push(p.to_str().unwrap().replace('\\', "/"))
        }
    }
    inputs.sort();
    let mut sum = Sha256::new();
    for f in inputs {
        println!("cargo:rerun-if-changed={f}");
        let hash = Sha256::digest(fs::read(&f).unwrap());
        sum.update(format!("{hash:x}  {f}\n"));
    }
    println!("cargo:rustc-env=BUILD_INPUT_SHA256={:x}", sum.finalize());
    let out = format!("{}/app.o", env::var("OUT_DIR").unwrap());
    assert!(Command::new("windres")
        .args(["app.rc", "-O", "coff", "-o", &out])
        .status()
        .unwrap()
        .success());
    println!("cargo:rustc-link-arg={out}");
}
