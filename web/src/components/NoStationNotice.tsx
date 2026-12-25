import { Link } from "react-router-dom";
import { useAppState } from "../state";

/**
 * Why no station is open, as one sentence shared by every tab (New docking,
 * Setup, Ligands, Run, Results, Export, Settings).
 *
 * A saved project that has *gone* is deliberately not one of these sentences.
 * It used to be: every tab said "the saved project X is missing", which on a
 * fresh install with an inherited `arene_station_id` was the first and only
 * thing a new user saw, with no way past it. The id is dropped as soon as the
 * server says it is unknown, so those tabs now read as the ordinary empty
 * state, and the fact that a project went missing is told once by
 * `MissingSavedStationNotice` below - which a customer who really has lost a
 * project can read, and anyone else can dismiss.
 */
export function NoStationText() {
  const { savedStationUnlisted } = useAppState();
  if (savedStationUnlisted) {
    return (
      <>
        The saved project is not available for this login.{" "}
        <Link to="/stations">Projects</Link> lists the projects you can open.
      </>
    );
  }
  return <>Select a station first.</>;
}

export function NoStationCard() {
  return (
    <div className="card">
      <p style={{ margin: 0 }}>
        <NoStationText />
      </p>
    </div>
  );
}

/**
 * One dismissible line, shown wherever the user happens to be, saying that the
 * project this install had open is no longer there.
 *
 * Rendered once by `Layout`, never per tab: the app itself is working
 * normally, and this is news about something that already happened, not a
 * reason to stop. Picking or creating a project clears it too
 * (`setStationId`), because by then the user has answered it.
 */
export function MissingSavedStationNotice() {
  const { missingSavedStation, dismissMissingSavedStation } = useAppState();
  if (!missingSavedStation) return null;
  return (
    <div
      className="warn-banner"
      role="status"
      data-testid="missing-saved-station"
      style={{ marginBottom: "0.75rem" }}
    >
      The saved project <strong>{missingSavedStation}</strong> is no longer on this
      computer, so nothing is open. <Link to="/stations">Projects</Link> is where you can
      create or pick one.{" "}
      <button type="button" className="secondary" onClick={() => dismissMissingSavedStation()}>
        Dismiss
      </button>
    </div>
  );
}
