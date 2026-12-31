/**
 * The check the Run screen applies to the completion-webhook URL before it saves settings.
 *
 * The server (integrations/url_safety.py) accepts `http://localhost` only on a non-customer
 * install: on the shipped customer pack every webhook must be a public https address, and
 * `http://localhost` / `http://127.0.0.1` are refused when the run finishes. The hint used to
 * promise "(except localhost)" everywhere, so a lab on the pack was told it could do what the
 * server then refused (tier test 7.04). `customerInstall` is `licenseStatus.production`.
 */
export function webhookUrlProblem(raw: string, customerInstall: boolean): string | null {
  const text = raw.trim();
  if (!text) return null;
  try {
    const parsed = new URL(text);
    if (!["https:", "http:"].includes(parsed.protocol)) {
      return customerInstall
        ? "Webhook URL must be a public https address."
        : "Webhook URL must use https (or http://localhost for local testing).";
    }
    if (parsed.protocol === "http:") {
      if (customerInstall) {
        return "Only public https webhooks are allowed on this install (http and localhost addresses are refused).";
      }
      if (parsed.hostname !== "localhost") {
        return "Only https webhooks are allowed (except localhost).";
      }
    }
    if (parsed.username || parsed.password) {
      return "Webhook URL must not include credentials.";
    }
  } catch {
    return "Invalid webhook URL.";
  }
  return null;
}
