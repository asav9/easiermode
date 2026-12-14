# Troubleshooting

Common failure modes of the easymode / WarpTools / AreTomo3 / MissAlignment pipeline, and what easiermode does
about them. Most are checked automatically; this list explains the messages.

## Tool install (scripts/install_tools.sh)
- `STOP  no GPU found` or, in `warp.log`, `nothing provides __cuda needed by pytorch`: conda installs warp's
  CUDA build of PyTorch only where it sees a CUDA driver. Run the install on a GPU machine (HPC: an interactive
  GPU session). Only if you know the GPU nodes have a driver >= 570: `CONDA_OVERRIDE_CUDA=12.9 bash ...`.
- The install ended right after `== 1/5 warp` without a message: install_tools.sh before 0.3.0 did that on any
  error. Read the end of `<tools>/logs/warp.log`, or update easiermode (0.3.0 prints the last 40 log lines).
- `<tools> exists`: an earlier, unfinished install. With `--apply` in a terminal the script asks whether to
  delete it and start over; in a batch job, delete it by hand. A read-only (shared) install is never deleted.

## Raw data and mdocs (easiermode link)
- Only real tilt movies are linked (`*_tilt_*_angle_*.tif`); target, view and unsorted files are skipped.
- Only tilt-series mdocs (`*_ts_<number>.mrc.mdoc`) are kept. Windows paths in `SubFramePath` are reduced to the
  file name and Windows line endings are removed; both break parsing silently otherwise.
- Symlinks point directly at the raw files, never through another work folder (deleting that folder would
  break the links).
- Every frame an mdoc names must exist; `easiermode link --check` reports missing frames (must be 0).
- `.tif resolves outside raw-root`: the `--src` folder (or the movies in it) is made of symlinks, and the real
  files live elsewhere, so `link` refuses them. Seen when `--src` itself was a symlink to a temp folder whose
  movies and mdocs were again links to the instrument's real folder. Find where they really are, for one movie
  and one mdoc, with `readlink -f <file>` (and `ls -ld <src>` for the folder). If the movies and the mdocs
  resolve into one real folder, give that folder as `--src` and run the same command again. If they resolve
  into several folders, gather them first; `--src` takes one folder. Raw data is never changed by `link`.
  If the new run says `... is in mdoc_clean but not in this plan`, use a new working folder.

## Acquisition values (easiermode init)
- Pixel size: use the calibrated value of the frames; TIFF headers can be wrong.
- Dose is per TILT (one tilt image), not per frame and not total. `easiermode link` prints an estimate from the
  mdoc (dose rate x exposure / counting pixel^2). That estimate is the dose at the detector; the incident dose on
  lamellae or tissue is several times higher. Use your incident value; question it only if it is LOWER than the
  estimate.
- Raw-count (uint8) movies need a gain reference; `easiermode gain` converts a Gatan `.dm4`. The motion-correction
  log must not say `gain_path = null`.
- Tilt axis: easiermode always passes a fixed axis to AreTomo3 (default -84.2; set yours with
  `easiermode init --tilt-axis`). Without a fixed axis AreTomo3 can search the full range and distort tomograms.

## Alignment (AreTomo3)
- AreTomo3 can pick the 180-degree direction for some tilt series even with a fixed axis, so part of the dataset
  is mirrored. `easiermode recon` detects this after alignment and rotates those back (`recon.fix_axis180`);
  `easiermode axis` does the same by hand.
- `-TiltCor 1` for lamellae / pretilted samples, `0` for flat holey carbon (`recon.tilt_cor`).
- Dark tilts are kept (`-DarkTol 0.01`), else the tilt count no longer matches on import.
- `AreTomo failed` in the log must be 0: a failed tilt series could otherwise import an OLD alignment.
  easiermode stops before import when it sees failures.
- Re-aligning: AreTomo skips tilt series that already have a volume or a stale `.lock` file.

## easymode and warp_wrapper.py
- easymode runs `easymode/core/warp_wrapper.py` from its own env. `easiermode wrapper` patches it so easymode uses
  the easiermode settings (for example the gain reference). After an edit, `__pycache__` must be cleared or the edit
  is ignored; `easiermode wrapper` does both and keeps a backup.
- In a shared env the file is used by everyone: patch it only once, as the person who maintains the install.

## GPUs
- WarpTools `cuFFT CUFFT_INTERNAL_ERROR`: use one process per GPU (`--perdevice 1`) and check that no earlier
  copy of the run is still alive.
- easymode's AreTomo3 step uses every GPU that `nvidia-smi` shows; inside Slurm only the job's GPUs are visible.
- AreTomo3 says `libcuda.so.1` cannot be found: that is the GPU driver library, the one library not bundled in
  `<tools>/AreTomo3/lib`. Some clusters keep it outside the system path (found only after a module load). The
  wrapper `<tools>/AreTomo3/AreTomo3` looks in common driver folders; otherwise set `EASIERMODE_CUDA_DRIVER_DIR`
  to the folder that holds it.

## MissAlignment
- It must start from tilt-series XMLs that already hold the AreTomo3 alignment, and the final steps must NOT
  re-import AreTomo3 (that would overwrite the refined alignment). `easiermode recon` runs the right step order.
- Inside Slurm, `SLURM_NTASKS` makes Lightning try a distributed run; easiermode unsets it.
- Training (`train` mode) takes about 5-6 h per iteration on one modern GPU, 8 iterations by default: split it
  over several jobs; it resumes.

## Reconstruction and after
- A run that ends fast without an error: easymode and WarpTools can exit 0 without having done anything (a
  wrong path, a tool that could not start). After every step `easiermode recon` checks the files the step
  must leave (motion-corrected movies, tilt-series XMLs, stacks, `.aln`, tomograms) and stops with
  `ERROR: output check failed` if they are missing. For the alignment it also checks that each `.aln` is newer
  than its stack and has non-zero shifts, and after step 5 that every tilt in the tilt-series XML holds the
  AreTomo3 rotation and shifts (shift x stack pixel size). That XML check holds only right after step 5:
  MissAlignment later refines those values on purpose.
- `ERROR: output check failed ... step 2 (ts_import): N of N imported tilt series missing, e.g.
  warp_tiltseries/<name>.xml`, right after motion correction, although WarpTools printed `Successfully parsed N
  MDOC files, 0 failed`: a bug of easiermode before 2026-12-14. WarpTools `ts_import` writes only
  `tomostar/<name>.tomostar`; the tilt-series XMLs appear with step 3 (`ts_stack`). Fixed: step 2 now checks the
  `.tomostar` files. After updating easiermode, continue at step 2 (motion correction is not repeated). A run
  started with `easiermode run` (`engine=easiermode` in `easiermode_progress.log`):
  `easiermode resume --config <work>/easiermode.yaml --force --apply`. With `engine=easymode`, `resume --force`
  would start at step 1; use `easiermode recon --config <work>/easiermode.yaml --steps 01111111 --apply` instead.
- `Warning: data directory .../tomostar not found` in the log before step 2: harmless; the folder is made by the
  import.
- `Failed to process ... marked as unselected` (for example `System.OverflowException` in the CTF fit of one
  movie): WarpTools leaves that movie out and exits with 1 even when only 2 of 4000 failed. easiermode reads
  `Finished: N processed, M failed`, accepts up to 10% failed with a WARNING and goes on; more stops the run.
  The left-out tilts are simply missing from that tilt series.
- Check the handedness (`easiermode validate` reports it). Wrong handedness makes tomograms look like noise.
- Never delete `warp_frameseries/`: rebuilding it means hours of motion correction, and later steps
  (re-extraction, M) need it.
- Per-movie CTF numbers can all sit at the fit limit; the tilt-series CTF resolution in the XML is the useful one.
- Denoise: run iso, n2n and ddw separately on the same reconstruction and compare; do not chain them. Use the
  raw (not denoised) tomograms for subtomogram averaging.

## Cluster
- Wall-time limit: submit a chain (`easiermode sbatch recon --chain N`). Every stage is logged in
  `<work>/easiermode_progress.log`; `easiermode resume` continues after the last finished stage (finished movies,
  alignments and MissAlignment iterations are reused). On SIGTERM (time limit, scancel) easiermode stops its tools
  too, so no GPU stays busy.
- No GUIs and no `nohup ... &` on compute nodes; run in the foreground inside the job.
- Share project folders with your lab's group (setgid), not a domain-wide group.
