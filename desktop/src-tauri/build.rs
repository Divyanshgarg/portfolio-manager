fn main() {
    // An app manifest makes our own commands subject to capabilities, so only
    // the windows/origins a capability names can call them.
    tauri_build::try_build(
        tauri_build::Attributes::new()
            .app_manifest(tauri_build::AppManifest::new().commands(&["status", "open_logs"])),
    )
    .expect("failed to run tauri-build");
}
