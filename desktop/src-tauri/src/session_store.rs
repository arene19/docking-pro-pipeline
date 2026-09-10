//! Secure storage for desktop "remember me" session tokens.
//!
//! Always mirrors tokens to a local file (primary store). OS credential vaults
//! are used as a secondary store when available.

use std::env;
use std::fs;
use std::io::Write;
use std::path::PathBuf;

const KEYRING_SERVICE: &str = "Arene Docking";
const KEYRING_ACCOUNT: &str = "desktop-sso-session";
const FALLBACK_DIR: &str = ".arene-docking";

fn fallback_path() -> Option<PathBuf> {
    #[cfg(windows)]
    {
        if let Ok(appdata) = env::var("LOCALAPPDATA") {
            return Some(
                PathBuf::from(appdata)
                    .join("DockingProBuild")
                    .join("desktop-session.token"),
            );
        }
    }
    dirs::home_dir().map(|home| home.join(FALLBACK_DIR).join("desktop-session.token"))
}

fn store_fallback(token: &str) -> Result<(), String> {
    let path = fallback_path().ok_or_else(|| "Could not resolve session storage path".to_string())?;
    if let Some(parent) = path.parent() {
        #[cfg(unix)]
        {
            use std::os::unix::fs::DirBuilderExt;
            let mut builder = fs::DirBuilder::new();
            builder.recursive(true).mode(0o700);
            builder
                .create(parent)
                .map_err(|e| format!("Could not create session dir: {e}"))?;
        }
        #[cfg(not(unix))]
        {
            fs::create_dir_all(parent).map_err(|e| format!("Could not create session dir: {e}"))?;
        }
    }
    let mut file = fs::OpenOptions::new()
        .write(true)
        .create(true)
        .truncate(true)
        .open(&path)
        .map_err(|e| format!("Could not write saved session: {e}"))?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = fs::set_permissions(&path, fs::Permissions::from_mode(0o600));
    }
    file.write_all(token.as_bytes())
        .map_err(|e| format!("Could not write saved session: {e}"))?;
    Ok(())
}

fn load_fallback() -> Option<String> {
    let path = fallback_path()?;
    let token = fs::read_to_string(path).ok()?;
    let token = token.trim().to_string();
    if token.is_empty() {
        None
    } else {
        Some(token)
    }
}

fn clear_fallback() -> Result<(), String> {
    if let Some(path) = fallback_path() {
        let _ = fs::remove_file(path);
    }
    Ok(())
}

fn store_keyring(token: &str) {
    if let Ok(entry) = keyring::Entry::new(KEYRING_SERVICE, KEYRING_ACCOUNT) {
        let _ = entry.set_password(token);
    }
}

fn load_keyring() -> Option<String> {
    if let Ok(entry) = keyring::Entry::new(KEYRING_SERVICE, KEYRING_ACCOUNT) {
        if let Ok(token) = entry.get_password() {
            let token = token.trim().to_string();
            if !token.is_empty() {
                return Some(token);
            }
        }
    }
    None
}

pub fn save_session_token(token: &str) -> Result<(), String> {
    store_fallback(token)?;
    store_keyring(token);
    Ok(())
}

pub fn load_session_token() -> Option<String> {
    if let Some(token) = load_fallback() {
        return Some(token);
    }
    load_keyring()
}

pub fn clear_session_token() -> Result<(), String> {
    if let Ok(entry) = keyring::Entry::new(KEYRING_SERVICE, KEYRING_ACCOUNT) {
        let _ = entry.delete_credential();
    }
    clear_fallback()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fallback_path_is_non_empty() {
        assert!(fallback_path().is_some());
    }
}
