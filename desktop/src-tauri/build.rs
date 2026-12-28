fn main() {
    println!("cargo:rerun-if-env-changed=VORPAL_SERVER_URL");
    tauri_build::build()
}
