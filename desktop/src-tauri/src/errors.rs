//! The error catalogue, as the desktop shell sees it.
//!
//! The shell has to show coded errors *before* the API exists — WSL turned off,
//! the runtime missing, port 8000 taken — which is precisely when no help page
//! and possibly no network is reachable. So it needs its own copy of the
//! catalogue.
//!
//! It is the same file, embedded at build time, not a hand-copied table:
//! `src/docking_pro/errors/catalogue.json`. A Rust table typed out beside the
//! Python one drifts from it within two releases, and then the error a user
//! quotes means one thing to them and another to us.
//!
//! Adding a start-up code means editing that JSON file and nothing here.

use serde::Deserialize;
use std::collections::HashMap;
use std::sync::OnceLock;

/// The catalogue, embedded from the single source of truth in the Python tree.
const CATALOGUE_JSON: &str = include_str!("../../../src/docking_pro/errors/catalogue.json");

/// The code every unexpected failure becomes.
pub const UNEXPECTED_CODE: &str = "E9000";

/// Reference alphabet without the characters people mistype reading a code off a
/// screen into an email: 0/O and 1/I/L. Kept identical to the Python side.
const REF_ALPHABET: &[u8] = b"23456789ABCDEFGHJKMNPQRSTUVWXYZ";
const REF_GROUP: usize = 3;

#[derive(Debug, Clone, Deserialize)]
pub struct CatalogueEntry {
    pub title: String,
    pub hint: String,
    #[serde(default)]
    pub area: String,
    #[serde(default)]
    pub status: Option<u16>,
    #[serde(default)]
    pub retired: bool,
}

#[derive(Debug, Deserialize)]
struct Catalogue {
    #[serde(default)]
    help_base_url: Option<String>,
    codes: HashMap<String, CatalogueEntry>,
}

fn catalogue() -> &'static Catalogue {
    static CATALOGUE: OnceLock<Catalogue> = OnceLock::new();
    CATALOGUE.get_or_init(|| {
        serde_json::from_str(CATALOGUE_JSON).expect("catalogue.json is embedded and must parse")
    })
}

/// A coded failure with a reference of its own, ready to show and to log.
#[derive(Debug, Clone, serde::Serialize)]
pub struct AreneError {
    pub code: String,
    pub title: String,
    pub hint: String,
    #[serde(rename = "ref")]
    pub reference: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub help_url: Option<String>,
    /// For us: goes in the log and in a report, never on its own into the window.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub detail: Option<String>,
}

impl AreneError {
    pub fn new(code: &str, detail: Option<String>) -> Self {
        let entry = lookup(code);
        let resolved = if catalogue()
            .codes
            .get(code)
            .map(|e| !e.retired)
            .unwrap_or(false)
        {
            code
        } else {
            UNEXPECTED_CODE
        };
        AreneError {
            code: resolved.to_string(),
            title: entry.title.clone(),
            hint: entry.hint.clone(),
            reference: new_ref(),
            help_url: help_url(resolved),
            detail,
        }
    }

    /// The one line a report's reference is meant to find.
    pub fn log_message(&self) -> String {
        match &self.detail {
            Some(d) => format!("{} ref {}: {} | {}", self.code, self.reference, self.title, d),
            None => format!("{} ref {}: {}", self.code, self.reference, self.title),
        }
    }

    /// What the window shows: code and reference together, as the docs promise.
    pub fn display_code(&self) -> String {
        format!("{} · ref {}", self.code, self.reference)
    }
}

/// The entry for `code`, falling back to `E9000` for anything unknown or retired.
/// Never panics: an error path is the worst place to add a second failure.
pub fn lookup(code: &str) -> &'static CatalogueEntry {
    let codes = &catalogue().codes;
    match codes.get(code) {
        Some(entry) if !entry.retired => entry,
        _ => codes
            .get(UNEXPECTED_CODE)
            .expect("E9000 must exist in the catalogue"),
    }
}

/// The help page for `code`, or `None` while no documentation host is configured.
pub fn help_url(code: &str) -> Option<String> {
    let base = catalogue().help_base_url.as_deref()?;
    if base.is_empty() {
        return None;
    }
    Some(format!("{}/{}", base.trim_end_matches('/'), code))
}

/// A fresh reference, e.g. `7KQ-4F2`.
pub fn new_ref() -> String {
    use rand::Rng;
    let mut rng = rand::thread_rng();
    let mut pick = |n: usize| -> String {
        (0..n)
            .map(|_| REF_ALPHABET[rng.gen_range(0..REF_ALPHABET.len())] as char)
            .collect()
    };
    format!("{}-{}", pick(REF_GROUP), pick(REF_GROUP))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn catalogue_parses_and_has_the_startup_codes() {
        let codes = &catalogue().codes;
        assert!(codes.contains_key(UNEXPECTED_CODE));
        // The codes the shell itself raises, before the API exists.
        for code in ["E1009", "E1020", "E1021", "E1022", "E1023", "E1024", "E1025", "E1026"] {
            let entry = codes.get(code).unwrap_or_else(|| panic!("missing {code}"));
            assert!(!entry.title.is_empty(), "{code} has no title");
            assert!(!entry.hint.is_empty(), "{code} has no hint");
        }
    }

    #[test]
    fn unknown_code_becomes_unexpected() {
        let err = AreneError::new("E0000", None);
        assert_eq!(err.code, UNEXPECTED_CODE);
    }

    #[test]
    fn reference_is_shaped_like_the_docs_say() {
        let r = new_ref();
        assert_eq!(r.len(), REF_GROUP * 2 + 1);
        assert_eq!(r.as_bytes()[REF_GROUP], b'-');
        for (i, b) in r.bytes().enumerate() {
            if i == REF_GROUP {
                continue;
            }
            assert!(REF_ALPHABET.contains(&b), "{r} has an ambiguous character");
        }
    }

    #[test]
    fn log_message_carries_code_and_reference() {
        let err = AreneError::new("E1020", Some("wsl --status returned 1".into()));
        let line = err.log_message();
        assert!(line.starts_with("E1020 ref "));
        assert!(line.contains("wsl --status returned 1"));
        assert!(err.display_code().contains(&err.reference));
    }
}
