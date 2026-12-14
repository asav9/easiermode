# easiermode

Cryo-ET helper: raw tilt-series movies + mdocs -> clean working folder -> easymode (+ MissAlignment)
reconstruction -> validation, denoise and segmentation. Agent rules: `CLAUDE.md`. Troubleshooting: `docs/TROUBLESHOOTING.md`.

easiermode is an independent helper that drives easymode; it is not part of easymode or made by its authors.

Commands: `setup`, `init`, `link` (+ `--check`), `gain`, `wrapper`, `recon`, `resume`, `axis`, `validate`, `post`, `status`, `sbatch`.

## Install (once per user)

Your lab already has the tools installed: follow `QUICKSTART.md` (one page). Otherwise follow `USER_GUIDE.md`. Three ways: by hand; upload it to Claude chat, which asks what it needs and writes the
exact commands for you to copy; or with Claude Code on your workstation ("Read USER_GUIDE.md, set up easiermode and
run my first dataset"). If your HPC does not allow AI agents, use it by hand or with Claude chat there.

## Use

Every command that creates files only prints its plan unless `--apply` is given.

```bash
# 0. once per user (required; nothing lab-specific is built in): where your tools are
easiermode setup --apply              # finds <repo>/tools; other place: --tools-root <folder>  -> ~/.easiermode/settings.yaml

# The short way: one command does steps 1-5 below (init, link, link check, gain, wrapper, recon) and stops at
# the first real problem. On an HPC submit node it prepares everything and writes the batch job chain instead.
easiermode run --src <raw dataset folder> --work <work> --apix 0.925 --dose <e/A^2 per tilt> --apply

# Step by step:
# 1. project config + tool check (prints the config; --apply writes <work>/easiermode.yaml)
easiermode init --src <raw dataset folder> --work <work> --apix 0.925 --dose <e/A^2 per tilt> --apply   # gain ref found automatically
# optional: --missalignment off|pretrained|train   (default off = no MissAlignment)
#           --denoise-out <folder> --segment-out <folder>   (default: inside <work>)
#           --tilt-axis <deg> (default -84.2, tested on a Krios + K3; check yours)
#   --src is the raw data of THIS project (any folder; links point only into it; work must be outside it)

# 2. edit the values marked CHECK in <work>/easiermode.yaml

# 3. link raw movies + clean mdocs (dry-run first, then --apply), then validate
easiermode link --config <work>/easiermode.yaml
easiermode link --config <work>/easiermode.yaml --apply
easiermode link --config <work>/easiermode.yaml --check

# 4. once per easymode env: patch warp_wrapper.py so easymode reads easiermode settings (backup first)
easiermode wrapper --config <work>/easiermode.yaml --apply
#    undo: easiermode wrapper --config ... --restore --apply

# 5. everything in one command (GPU, hours); dry-run first. Runs, in order:
#    steps 1-4 -> tilt-axis check (TS at tilt_axis+180 rotated back; recon.fix_axis180)
#    -> step 5 -> MissAlignment (if missalignment.mode is not off) -> steps 6-8 (tomograms)
#    -> validate -> denoise (if denoise.enabled) -> segment (if segment.enabled)
easiermode recon --config <work>/easiermode.yaml
easiermode recon --config <work>/easiermode.yaml --apply
#    switches for one run (override easiermode.yaml): --denoise / --no-denoise, --segment / --no-segment
#    --steps 00011111 = restart from AreTomo3;  --engine easiermode = same commands without easymode

# 5b. only validate + denoise + segment on tomograms that already exist
easiermode post --config <work>/easiermode.yaml --apply

# 5c. tilt-axis check alone (light): report; --apply rotates 180-degree flips back (backup first),
#     then re-import with: easiermode recon --config ... --steps 00001111 --apply
easiermode axis --config <work>/easiermode.yaml

# 5d. on the HPC (site: hpc): recon/post refuse to run outside Slurm; write job scripts, then submit them
easiermode sbatch recon --config <work>/easiermode.yaml --chain 2 --apply   # job 1 + a resume job if job 1 is cut
bash <work>/slurm/easiermode_chain_<time>.sh                     # submits the chain; resources: slurm: section

# 5e. a run stopped (time limit, node failure, Ctrl+C)? Each stage is logged in <work>/easiermode_progress.log
easiermode resume --config <work>/easiermode.yaml                # says where it stopped and what it will run
easiermode resume --config <work>/easiermode.yaml --apply        # continues there (HPC: easiermode sbatch resume)
#     first time on the cluster: check which GPUs a job gets (tiny job, 1 min)
sbatch scripts/hpc_gpu_probe.sbatch; sbatch --gres=gpu:1 scripts/hpc_gpu_probe.sbatch
#     once per install (your lab's shared install or your own): WarpTools, easymode, AreTomo3, MissAlignment; dry-run, then --apply
bash scripts/install_tools.sh [--apply]                       # -> <repo>/tools (other place: --root <folder>)

# 6. progress of all stages (add --tools to check envs, AreTomo3, easymode settings, GPUs)
easiermode status --config <work>/easiermode.yaml --tools
```

`easiermode init` refuses to run without `~/.easiermode/settings.yaml` (written by `easiermode setup`; tools only, the raw
data folder is given per project). The project config
copies those values, so the later commands only need `<work>/easiermode.yaml`.

## Tests

```bash
conda activate easiermode
python -m pytest -q <repo>/tests
```

## License

Copyright (C) 2026 Van Andel Institute. easiermode is free software under the GNU General Public License,
version 3 or (at your option) any later version (`GPL-3.0-or-later`); full text in `LICENSE`. It comes with NO
WARRANTY. Third-party notices and the record of the changes easiermode makes to easymode's `warp_wrapper.py` are in
`NOTICE.md`.

## Built on

easiermode was developed with the help of Claude Code (Anthropic), an AI coding assistant.

easiermode only drives these tools; it does not include them (they are downloaded from their own sources, with
their own licenses and notices). The tools' authors do not endorse easiermode; their names appear here only to
cite their work. Please cite them when you publish results made with easiermode.

| Tool | License | Cite |
|---|---|---|
| Warp / WarpTools | GPL-3.0 | Tegunov D, Cramer P. Real-time cryo-electron microscopy data preprocessing with Warp. *Nat Methods* 16, 1146-1152 (2019). [doi:10.1038/s41592-019-0580-y](https://doi.org/10.1038/s41592-019-0580-y) |
| | | Tegunov D, Xue L, Dienemann C, Cramer P, Mahamid J. Multi-particle cryo-EM refinement with M visualizes ribosome-antibiotic complex at 3.5 A in cells. *Nat Methods* 18, 186-193 (2021). [doi:10.1038/s41592-020-01054-7](https://doi.org/10.1038/s41592-020-01054-7) |
| AreTomo3 | BSD-3-Clause | Peck A, Yu Y, Paraan M, et al., Zheng S. AreTomoLive: automated reconstruction of comprehensively corrected and denoised cryo-electron tomograms in real time and at high throughput. *Nat Methods* 23, 1121-1125 (2026). [doi:10.1038/s41592-026-03093-y](https://doi.org/10.1038/s41592-026-03093-y) |
| | | Zheng S, Wolff G, Greenan G, et al., Agard DA. AreTomo: An integrated software package for automated marker-free, motion-corrected cryo-electron tomographic alignment and reconstruction. *J Struct Biol X* 6, 100068 (2022). [doi:10.1016/j.yjsbx.2022.100068](https://doi.org/10.1016/j.yjsbx.2022.100068) |
| easymode | GPL-3.0-or-later | So-Last MGF, Hale T, Burt A, Allegretti M. Easymode: general pretrained networks for cellular cryo-ET enable flexible approaches to subtomogram averaging. *bioRxiv* (2026). [doi:10.64898/2026.05.19.726344](https://doi.org/10.64898/2026.05.19.726344) |
| easymode denoiser (`--denoise`) | (part of easymode) | Distilled from IsoNet2; easymode asks to cite it when you use the denoised tomograms: Liu YT, Fan H, Jih J, Tran L, Zhang X, Zhou ZH. IsoNet2 determines cellular structures at submolecular resolution without averaging. *bioRxiv* (2025). [doi:10.64898/2025.12.09.693325](https://doi.org/10.64898/2025.12.09.693325) |
| MissAlignment | BSD-3-Clause | Chaillet ML, van Loenhout J, Leung MR, Burt A, Tegunov D. MissAlignment teaches itself better cryo-ET tilt-series alignment by making it worse. *bioRxiv* (2026). [doi:10.64898/2026.04.29.721716](https://doi.org/10.64898/2026.04.29.721716) |

Preprints may since have been published in a journal; check the tool's own page for its current citation.
