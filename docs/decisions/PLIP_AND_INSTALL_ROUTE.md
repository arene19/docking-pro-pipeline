# Decision brief: PLIP licensing and the Windows install route

2026-12-06 · Arene Docking 1.0.2 · **Not legal advice; confirm with counsel.**
Inputs: [THIRD_PARTY_LICENSES.md](../THIRD_PARTY_LICENSES.md), [INSTALL_OPTIONS.md](../INSTALL_OPTIONS.md),
[THIRD_PARTY_NOTICES.txt](../../THIRD_PARTY_NOTICES.txt).

## A. PLIP (GPL-2.0-only, plus the Open Babel Python bindings it loads)

**Where it runs today** (grep only; nothing changed). Both call sites already start a
separate Python process, but only one of them keeps PLIP away from our code:

- `viz/pose_interactions.py:597` (`_PLIP_WORKER`, run with `sys.executable -c`): a small
  script that imports only `plip` and the standard library and returns JSON. This is
  already close to arm's length. If PLIP is missing, it falls back to the built-in
  `detect_interactions_geometric`.
- `pipeline/analysis.py:303` (`_analyze_plip_complex`, run in the worker started at
  `:546`): the worker imports `docking_pro.pipeline.analysis` and calls PLIP from our
  proprietary code in **one process**. This is the HIGH-risk combination. If PLIP is
  absent, `run_plip_analysis` returns `None` (`:672`).
- Gated as a Pro feature (`licensing/tier_manager.py:56`). It feeds the PLIP CSV,
  heatmap, interaction score, shared-pocket and ELN fields.

| Option | Effort | Residual legal risk | What users see |
|---|---|---|---|
| **1. Arm's-length CLI.** Every PLIP call goes through one standalone wrapper (only `plip` + stdlib; complex PDB in, JSON out), modelled on `_PLIP_WORKER`. Our code then classifies and scores the JSON. Publish the wrapper under GPL and keep the source offer for PLIP and Open Babel. | **3–5 days**: refactor the batch worker, check its CSV matches today's output on the benchmark set, add tests. | **Low–medium.** Data passed over files or pipes between separate programs is the usual "aggregation" reading (the same pattern as `obabel`/`gnina`). We still distribute GPL code, so notices and the source offer are required (the notices file now exists). | None. Same features and numbers. |
| **2. Optional add-on the user installs.** Drop `plip` and the Open Babel Python bindings from the image. Ship an "Enable interaction analysis" script that pip-installs them on the customer's machine. | **1–2 days**: Dockerfile, installer script, UI hint and docs. The code already handles PLIP being missing. | **Lowest for distribution:** we no longer ship PLIP. Best done together with 1, so the combination never exists even on the customer's machine. | Extra step. Air-gapped labs need a wheel bundle. Off by default, so the geometric fallback is visible in results. The Pro feature list needs a footnote. |
| **3. Replace with in-house detection.** Extend `detect_interactions_geometric` to cover all PLIP categories (H-bond, hydrophobic, π-stack, π-cation, salt bridge, halogen, water and metal bridges), or adopt ProLIF (Apache-2.0; check MDAnalysis's license first). | **3–5 weeks**, mostly validation against PLIP on the benchmark set and the heatmap and score. | **None** for PLIP. Open Babel stays CLI-only. | Interaction counts and scores shift, so results need revalidation and release notes. No more "PLIP" citation in methods. |
| **4. Accept GPL obligations.** License the server code under GPL-2.0 and give customers its source. | Low engineering, high business cost. | Compliance only. | Customers may modify and redistribute the code, and tier and licence checks can be removed. Undercuts the paid model. |

**Recommendation: Option 1 now, before the beta widens.** It is small, keeps the science
unchanged, and makes PLIP use the same arm's-length pattern counsel will review for
Open Babel and GNINA. Ask counsel whether they also want **2** (shipping no PLIP at all).
If so, it costs about two more days on top of 1. Put **3** on the roadmap, because it
removes the dependency for good. Reject **4**.

## B. Install route

**Confirm INSTALL_OPTIONS:** B (bundled WSL distro) as the default, E (lab server + thin
clients) for Enterprise. Licensing adds three adjustments:

- A bundled distro means **we** distribute a whole Linux rootfs, not just an image the
  customer pulls. Ship `THIRD_PARTY_NOTICES.txt` in the pack, keep
  `/usr/share/doc/*/copyright` in the rootfs (don't strip it to save space), and cover
  the Debian/Ubuntu GPL packages with the same source offer.
- Dropping Docker Desktop also removes its paid-subscription requirement for larger
  organisations. That is one more reason for B over A.
- GPU packs: before shipping a GPU rootfs, confirm that the CUDA and cuDNN files we
  include are on NVIDIA's redistributable list. The NVIDIA driver itself stays on the
  Windows host.
- E and a future hosted offering (D) carry the same obligations whenever we hand over
  an image. A hosted service where nothing is distributed would avoid them, because no
  AGPL code was found.

**Recommendation:** go ahead with the B spike as planned. Make "notices + source offer
present in pack" a release-gate check (`assert-customer-pack.sh`).
