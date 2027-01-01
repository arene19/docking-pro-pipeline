/**
 * A message that has to survive the sign-out itself.
 *
 * Signing out replaces the Layout (and anything it was showing) with the login
 * page, so a notice set from Layout.onSignOut was never seen. Layout leaves it
 * here; the login page takes it, once.
 */
let pending: string | null = null;

export function setSignOutNotice(message: string | null): void {
  pending = message;
}

export function takeSignOutNotice(): string | null {
  const message = pending;
  pending = null;
  return message;
}
