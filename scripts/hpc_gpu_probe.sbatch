#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Van Andel Institute. Free software under the GNU GPL v3 or later: see LICENSE and NOTICE.md.
# easiermode HPC GPU probe (tiny job, about 1 min): which GPUs does a job get with the slurm: values that
# easiermode sbatch writes? Answers "does a job reach a GPU node, and is --gres possible here?".
# Rules: one node, CPUs/memory/time stated. Submit on your cluster login node:
#   sbatch --partition=<GPU partition> hpc_gpu_probe.sbatch               (no --gres, no constraint)
#   sbatch --partition=<GPU partition> --gres=gpu:1 hpc_gpu_probe.sbatch  (plus a GPU request through GRES)
# (leave --partition out if your cluster sends jobs to GPU nodes without one)
# Then read the two easiermode_gpu_probe_<jobid>.out files in the folder you submitted from.
#SBATCH --job-name=easiermode_gpu_probe
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=1
#SBATCH --mem=2G
#SBATCH --time=00:05:00
#SBATCH --output=easiermode_gpu_probe_%j.out

echo "job ${SLURM_JOB_ID} on $(hostname) at $(date)"
echo "CUDA_VISIBLE_DEVICES=${CUDA_VISIBLE_DEVICES:-unset}"
echo "SLURM_JOB_GPUS=${SLURM_JOB_GPUS:-unset}  SLURM_GPUS_ON_NODE=${SLURM_GPUS_ON_NODE:-unset}"
echo "--- nvidia-smi -L (GPUs this job can see)"
nvidia-smi -L || echo "nvidia-smi failed: no GPU visible"
echo "--- GPU driver (easiermode tools are CUDA 12.9 builds: need >= 570)"
nvidia-smi --query-gpu=index,name,driver_version,memory.total --format=csv 2>/dev/null || echo "unknown"
echo "--- allocation"
scontrol show job "${SLURM_JOB_ID}" | grep -E "TRES|Gres|Features|Partition|NodeList"
echo "--- easiermode user settings (easiermode setup)"
cat ~/.easiermode/settings.yaml 2>/dev/null || echo "none yet (run easiermode setup)"
echo "end $(date)"
