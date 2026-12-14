//! Secure storage for desktop "remember me" session tokens.
//!
//! 12#6: the OS credential vault (Windows Credential Manager, macOS Keychain,
//! Secret Service) is the primary store. The plaintext file is used only when
//! the vault cannot store the token; it is created owner-only (0600) on Unix,
//! and any copy left by an older build is removed once the vault holds the token.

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
    let mut options = fs::OpenOptions::new();
    options.write(true).create(true).truncate(true);
    #[cfg(unix)]
    {
        // Created owner-only, rather than chmod'ed after the umask applied.
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    let mut file = options
        .open(&path)
        .map_err(|e| format!("Could not write saved session: {e}"))?;
    #[cfg(unix)]
    {
        // An existing file keeps its old mode through open(); tighten it and fail if we can't.
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(&path, fs::Permissions::from_mode(0o600))
            .map_err(|e| format!("Could not protect saved session file: {e}"))?;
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
        match fs::remove_file(&path) {
            Ok(()) => {}
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => {}
            Err(e) => {
                return Err(format!(
                    "Could not delete the saved login at {}: {e}",
                    path.display()
                ))
            }
        }
    }
    Ok(())
}

fn store_keyring(token: &str) -> Result<(), String> {
    let entry = keyring::Entry::new(KEYRING_SERVICE, KEYRING_ACCOUNT).map_err(|e| e.to_string())?;
    entry.set_password(token).map_err(|e| e.to_string())?;
    // Only trust the vault if it reads the token back (some Linux setups
    // accept a write to a session-only or locked collection).
    match entry.get_password() {
        Ok(saved) if saved.trim() == token.trim() => Ok(()),
        Ok(_) => Err("credential vault returned a different value".to_string()),
        Err(e) => Err(e.to_string()),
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
    match store_keyring(token) {
        Ok(()) => {
            // The vault has it: drop any plaintext copy (including one written
            // by an older build, which always mirrored to the file).
            if let Err(err) = clear_fallback() {
                eprintln!("[Arene Docking] {err}");
            }
            Ok(())
        }
        Err(vault_err) => {
            eprintln!(
                "[Arene Docking] Credential vault unavailable ({vault_err}); \
                 saving login to an owner-only file instead."
            );
            store_fallback(token)
        }
    }
}

pub fn load_session_token() -> Option<String> {
    // Vault first: a stale plaintext file must never shadow it.
    if let Some(token) = load_keyring() {
        return Some(token);
    }
    load_fallback()
}

/// Remove the saved login everywhere. Errors if a copy could not be removed,
/// so logout never reports success while the token is still on disk.
pub fn clear_session_token() -> Result<(), String> {
    let vault = match keyring::Entry::new(KEYRING_SERVICE, KEYRING_ACCOUNT) {
        Ok(entry) => match entry.delete_credential() {
            Ok(()) | Err(keyring::Error::NoEntry) => Ok(()),
            Err(e) => Err(format!("Could not delete the saved login from the credential vault: {e}")),
        },
        // No vault on this machine: nothing can be stored there either.
        Err(_) => Ok(()),
    };
    let file = clear_fallback();
    match (vault, file) {
        (Ok(()), Ok(())) => Ok(()),
        (Err(e), Ok(())) | (Ok(()), Err(e)) => Err(e),
        (Err(a), Err(b)) => Err(format!("{a}; {b}")),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fallback_path_is_non_empty() {
        assert!(fallback_path().is_some());
    }

    // 12#6: the plaintext file is created owner-only, not chmod'ed afterwards.
    #[cfg(unix)]
    #[test]
    fn fallback_file_is_created_owner_only() {
        use std::os::unix::fs::PermissionsExt;
        let dir = tempfile::tempdir().unwrap();
        std::env::set_var("HOME", dir.path());
        store_fallback("tok-123").unwrap();
        let path = fallback_path().unwrap();
        let mode = fs::metadata(&path).unwrap().permissions().mode() & 0o777;
        assert_eq!(mode, 0o600);
        assert_eq!(load_fallback().as_deref(), Some("tok-123"));
        clear_fallback().unwrap();
        assert!(!path.exists());
        // Removing an absent file is not an error.
        clear_fallback().unwrap();
    }
}
