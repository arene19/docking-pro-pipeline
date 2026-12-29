# shellcheck shell=bash
#
# resolve_maintenance_end -- turn a relative maintenance window into a date.
#
# The house standard is TWELVE MONTHS of updates from the day the key is issued,
# so the date every vendor command wants is almost always "a year from today".
# Computing that by hand is how a key gets minted for 2027-01-29 when 2027-12-29
# was meant, and a wrong window is invisible until a customer cannot update.
#
#   +12m        -> twelve months from today, UTC
#   +2y         -> two years from today, UTC
#   2028-01-31  -> unchanged
#
# WHAT THIS DOES NOT DO, deliberately: it does not default, and it does not
# validate. PR #189 made the window an explicit argument precisely because a
# default of 2099-12-31 shipped 75-year windows in silence; a relative form is
# still the caller naming a window out loud, which an omitted argument is not.
# And every caller runs its own shape, calendar and not-in-the-past checks AFTER
# this returns -- so a resolved date is checked exactly as a typed one is, and
# this file cannot bless a date those checks would refuse.
#
# `date -u -d` is GNU. Verified in both Git Bash and WSL Ubuntu on the vendor
# box; releases are cut on Linux/WSL, so GNU date is the release toolchain's.

resolve_maintenance_end() {
  local raw="${1:-}"
  local n unit resolved

  # Anything that is not a relative form passes through untouched, the empty
  # string included: "required" is the caller's check to make, not this one's.
  if [[ ! "${raw}" =~ ^\+([0-9]+)([a-zA-Z]+)$ ]]; then
    printf '%s' "${raw}"
    return 0
  fi

  n="${BASH_REMATCH[1]}"
  unit="${BASH_REMATCH[2]}"

  case "${unit}" in
    m|mo|month|months) unit="months" ;;
    y|yr|year|years)   unit="years" ;;
    d|day|days)        unit="days" ;;
    *)
      echo "[maintenance-window] ERROR: '${raw}' is not a window I understand." >&2
      echo "  Use +12m (months), +2y (years), +90d (days), or a literal YYYY-MM-DD." >&2
      echo "  The house standard is +12m -- twelve months of updates from issue." >&2
      return 2
      ;;
  esac

  if [[ "${n}" -eq 0 ]]; then
    echo "[maintenance-window] ERROR: '${raw}' is a zero-length window." >&2
    echo "  The key would be born on the last day of its own update window." >&2
    return 2
  fi

  resolved="$(date -u -d "+${n} ${unit}" +%Y-%m-%d 2>/dev/null || true)"
  if [[ -z "${resolved}" ]]; then
    echo "[maintenance-window] ERROR: could not resolve '${raw}'." >&2
    echo "  This needs GNU date (date -u -d); releases are cut on Linux/WSL." >&2
    return 2
  fi

  echo "[maintenance-window] ${raw} resolves to ${resolved} (UTC, from $(date -u +%Y-%m-%d))." >&2
  printf '%s' "${resolved}"
}
