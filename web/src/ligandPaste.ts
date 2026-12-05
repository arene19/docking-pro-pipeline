/** Shared SMILES paste parsing for New docking (First-run) and the Ligands page. */

export function stripPasteCell(value: string): string {
  const trimmed = value.trim().replace(/^﻿/, "");
  if (
    (trimmed.startsWith('"') && trimmed.endsWith('"') && trimmed.length >= 2) ||
    (trimmed.startsWith("'") && trimmed.endsWith("'") && trimmed.length >= 2)
  ) {
    return trimmed.slice(1, -1).trim();
  }
  return trimmed;
}

/** Column titles such as ligand_id,smiles are not compounds. */
export function isLigandPasteHeader(id: string, smiles: string): boolean {
  const left = stripPasteCell(id).toLowerCase();
  const right = stripPasteCell(smiles).toLowerCase();
  const idHeader = left === "ligand_id" || left === "name" || left === "id" || left === "compound_id";
  const smilesHeader = right === "smiles" || right === "smile" || right === "canonical_smiles";
  return idHeader && smilesHeader;
}

/**
 * Parse pasted lines: `name,smiles`, `name<TAB>smiles`, `name smiles`, or a bare SMILES
 * (named ligand_1, ligand_2, …). Whitespace in names becomes `_`.
 * `maxLigands` caps the result; rows past it are counted in `cutShort`.
 */
export function parseSmilesPaste(
  text: string,
  maxLigands = Infinity,
): {
  ligands: Record<string, { smiles: string; active: boolean }>;
  cutShort: number;
} {
  const ligands: Record<string, { smiles: string; active: boolean }> = {};
  let auto = 1;
  let cutShort = 0;
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;
    let id = "";
    let smiles = "";
    if (line.includes(",")) {
      const [a, ...rest] = line.split(",");
      id = stripPasteCell(a);
      smiles = stripPasteCell(rest.join(","));
    } else if (line.includes("\t")) {
      const [a, ...rest] = line.split("\t");
      id = stripPasteCell(a);
      smiles = stripPasteCell(rest.join("\t"));
    } else {
      const ws = line.match(/^([A-Za-z0-9_.-]+)\s+(\S.*)$/);
      if (ws) {
        id = stripPasteCell(ws[1]);
        smiles = stripPasteCell(ws[2]);
      } else {
        id = `ligand_${auto++}`;
        smiles = line;
      }
    }
    if (!id || !smiles || isLigandPasteHeader(id, smiles)) continue;
    if (Object.keys(ligands).length >= maxLigands) {
      cutShort += 1;
      continue;
    }
    ligands[id.replace(/\s+/g, "_")] = { smiles, active: true };
  }
  return { ligands, cutShort };
}
