// Hide console on Windows in all builds (release and dev desktop testing).
#![cfg_attr(windows, windows_subsystem = "windows")]

fn main() {
    docking_pro_desktop_lib::run();
}
