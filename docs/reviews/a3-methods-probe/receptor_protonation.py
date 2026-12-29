"""A3 probe: render the methods paragraph for three receptor-protonation cases.

Probes the RENDERED TEXT, not the renderer. Controls are built in:
C1 must SHOW the receptor sentence (probe can find it) and C2 must NOT
(probe can report absence for a real reason, not a wrong key).
"""
import json, os, sys, pathlib

ROOT = pathlib.Path(sys.argv[1]).resolve()
SRC = pathlib.Path(sys.argv[2]).resolve()
os.environ["DOCKING_PRO_ROOT"] = str(ROOT)
sys.path.insert(0, str(SRC))

SENT = "Receptor structures were prepared with protonation"

def write_run(rid, *, protonation_flag, engine, notes):
    d = ROOT / "runs" / rid
    d.mkdir(parents=True, exist_ok=True)
    manifest = {
        "run_id": rid,
        "status": "completed",
        "inputs": {
            "docking_params": {"exhaustiveness": 8},
            "active_receptors": ["KRAS_G12C"],
            "active_ligands": ["lig1"],
        },
        "receptor_prep": {
            "KRAS_G12C": {
                "tool": "meeko",
                "heterogens_stripped": [],
                # exactly what orchestrator writes: ReceptorPrepRecord.as_dict()
                "preparation": {"protonation_engine": engine, "notes": notes},
            }
        },
        "environment": {},
        "warnings": [],
    }
    (d / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    snap = {
        "workflow": {"physiological_protonation": protonation_flag, "physiological_ph": 7.4},
        "receptors": {"KRAS_G12C": {"active": True}},
        "ligands": {"lig1": {}},
    }
    import yaml
    (d / "config_snapshot.yaml").write_text(yaml.safe_dump(snap), encoding="utf-8")
    return rid

cases = [
    ("c1_flag_true_pdbfixer", True, "pdbfixer",
     ["hydrogens added by PDBFixer at pH 7.40 (deterministic, seed 20251021)"]),
    ("c2_flag_false_pdbfixer", False, "pdbfixer",
     ["hydrogens added by PDBFixer at pH 7.40 (deterministic, seed 20251021)"]),
    ("c3_flag_true_openbabel", True, "openbabel",
     ["PDBFixer unavailable - hydrogens added by OpenBabel at pH 7.40 (obabel -p); "
      "missing residues and side-chain atoms were NOT rebuilt"]),
]
for rid, flag, engine, notes in cases:
    write_run(rid, protonation_flag=flag, engine=engine, notes=notes)

from docking_pro.export.methods_export import build_methods_paragraph

out = {}
for rid, *_ in cases:
    para = build_methods_paragraph(run_id=rid)
    body = para.split("\n\n")[0]
    out[rid] = body
    present = SENT in body
    print(f"--- {rid} ---")
    print(f"receptor-protonation sentence present: {present}")
    print(f"mentions 'OpenBabel'           : {'OpenBabel' in body}")
    print(f"mentions 'PDBFixer'            : {'PDBFixer' in body}")
    print(f"mentions 'rebuilt'/'residues'  : {('rebuilt' in body) or ('missing residue' in body)}")
    print(body)
    print()

print("=== comparison ===")


def strip_run_prefix(rid, body):
    """Drop the ``Run <id>: `` prefix, which differs by construction.

    Comparing the raw bodies answers "do two different run ids print different
    text", which is not the question and prints a reassuring False.
    """
    prefix = f"Run {rid}: "
    return body[len(prefix):] if body.startswith(prefix) else body


c1 = strip_run_prefix("c1_flag_true_pdbfixer", out["c1_flag_true_pdbfixer"])
c3 = strip_run_prefix("c3_flag_true_openbabel", out["c3_flag_true_openbabel"])
print("C1 == C3 with the run id removed (identical text, different engines):", c1 == c3)
print("C2 omits the sentence while receptors were protonated              :",
      SENT not in out["c2_flag_false_pdbfixer"])
# Control: the comparison above can still report a difference when there is one.
print("control -- C1 != C2 with the run id removed (probe can see a difference):",
      c1 != strip_run_prefix("c2_flag_false_pdbfixer", out["c2_flag_false_pdbfixer"]))
