fn main() {
    for name in ["VORPAL_SERVER_URL", "VORPAL_LICENCE_PUBLIC_KEY", "VORPAL_UPDATE_PUBLIC_KEY", "VORPAL_UPDATE_URL"] {
        println!("cargo:rerun-if-env-changed={name}");
    }
    tauri_build::build()
}
