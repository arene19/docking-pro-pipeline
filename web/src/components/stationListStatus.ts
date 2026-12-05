import type { StationList } from "../api";

/**
 * Why the openable-station list is empty (or short), in words a user can act on.
 * "No stations yet" is reserved for a disk with no station folders at all.
 */
export type StationListReason =
  | { kind: "loading"; text: string }
  | { kind: "error"; text: string }
  | { kind: "unopenable"; text: string }
  | { kind: "not-granted"; text: string }
  | { kind: "empty-can-create"; text: string }
  | { kind: "empty-cannot-create"; text: string }
  | { kind: "ok"; text: "" };

export function stationListReason(
  list: StationList | null,
  loadError: string | null,
): StationListReason {
  if (loadError) {
    return { kind: "error", text: `The station list could not be loaded: ${loadError}` };
  }
  if (!list) return { kind: "loading", text: "Loading stations…" };
  if (list.stations.length) return { kind: "ok", text: "" };

  const broken = (list.unreadable?.length || 0) + (list.incomplete?.length || 0);
  const hidden = list.hidden_count || 0;
  if (broken) {
    const extra = hidden
      ? ` ${hidden} other station folder${hidden === 1 ? " is" : "s are"} not granted to this login.`
      : "";
    return {
      kind: "unopenable",
      text:
        `No station can be opened: ${broken} station folder${broken === 1 ? " has" : "s have"} ` +
        `an unreadable or missing station.yaml; Projects lists each one with the reason.${extra}`,
    };
  }
  if (hidden) {
    return {
      kind: "not-granted",
      text:
        `${hidden} station${hidden === 1 ? " exists" : "s exist"} on this install, but this login ` +
        "has not been granted access to any of them. Ask an admin to grant you a station in Admin → Users.",
    };
  }
  if (list.can_create === false) {
    return {
      kind: "empty-cannot-create",
      text: "No stations yet. Only an admin can create one — ask an admin to create a station and grant it to you.",
    };
  }
  return { kind: "empty-can-create", text: "No stations yet — create one above." };
}
