import os

# Using the file you already have in your directory
# Note: Linux is case-sensitive, so make sure this exactly matches your filename!
input_pdb = "6WV3.pdb" 
protein_out = "6WV3_empty.pdb"
ligand_out = "native_warfarin_AnswerKey.pdb"

try:
    with open(input_pdb, 'r') as file:
        lines = file.readlines()

    with open(protein_out, 'w') as p_file, open(ligand_out, 'w') as l_file:
        for line in lines:
            # 1. Save standard amino acids to the empty protein file
            if line.startswith("ATOM") or line.startswith("TER"):
                p_file.write(line)
            
            # 2. Isolate ONLY the native S-Warfarin (SWF) for our Answer Key
            elif line.startswith("HETATM") and "SWF" in line:
                l_file.write(line)
                
    print("Success! Your existing 6WV3.pdb has been split.")
    print(f"-> Empty Target to dock into: {protein_out}")
    print(f"-> Your Ground-Truth Answer Key: {ligand_out}")

except FileNotFoundError:
    print(f"Error: Could not find {input_pdb}. Check if the 'w' and 'v' are lowercase (e.g., 6wv3.pdb) and update the script!")
