import { Link } from "react-router-dom";
import { useAppState } from "../state";

/**
 * Why no station is open, as one sentence shared by every tab (New docking,
 * Setup, Ligands, Run, Results, Export, Settings). After a saved station turns
 * out to be missing or denied, every tab says the same thing.
 */
export function NoStationText() {
  const { missingSavedStation, savedStationUnlisted } = useAppState();
  if (missingSavedStation) {
    return (
      <>
        The saved project <strong>{missingSavedStation}</strong> is missing.{" "}
        <Link to="/stations">Projects</Link> is where you can create or pick one.
      </>
    );
  }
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
