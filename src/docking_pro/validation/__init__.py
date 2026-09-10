"""Input validation helpers."""

from docking_pro.validation.smiles_validator import validate_smiles

__all__ = [
    "validate_smiles",
    "validate_pdb_file",
    "validate_receptor",
    "ValidationReport",
]


def __getattr__(name: str):
    if name == "validate_pdb_file":
        from docking_pro.validation.pdb_validator import validate_pdb_file

        return validate_pdb_file
    if name in {"validate_receptor", "ValidationReport"}:
        from docking_pro.validation import receptor_validation as module

        return getattr(module, name)
    raise AttributeError(name)
