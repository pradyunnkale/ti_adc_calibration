"""Central configuration: loads characterization/config.toml.

Random numbers: each (purpose, trial) pair owns an independent stream derived
from the master seed, so calibration noise, test noise and mismatch never share
draws and any single trial can be reproduced alone.
"""
import tomllib
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "characterization" / "config.toml"

STREAMS = {
    "mismatch": 0,
    "calibration_noise": 1,
    "test_noise": 2,
    "aperture_jitter": 3,
    "analytic": 4,
    "calibration_jitter": 5,
}


def load_config(quick=False, path=CONFIG_PATH):
    with open(path, "rb") as fh:
        cfg = tomllib.load(fh)
    overrides = cfg.pop("quick", {})
    if quick:
        for section, values in overrides.items():
            cfg[section].update(values)
    cfg["quick_mode"] = quick

    from adc import ADC_BITS, FS, NUM_CHANNELS
    adc = cfg["adc"]
    if (adc["aggregate_fs_hz"], adc["num_channels"], adc["bits"]) != (
            FS, NUM_CHANNELS, ADC_BITS):
        raise ValueError("config.toml [adc] disagrees with model/adc.py")
    return cfg


def rng_stream(master_seed, purpose, trial=0):
    seq = np.random.SeedSequence(master_seed, spawn_key=(STREAMS[purpose], trial))
    return np.random.default_rng(seq)
