"""Run options, passed from run.py through the environment."""
import os
import zlib
from pathlib import Path

import numpy as np

SEED = int(os.environ.get("TB_SEED", "1"))
LENGTH = int(os.environ.get("TB_LENGTH", "2000"))
OUT = Path(os.environ.get("TB_OUT", "."))


def rng(name):
    """Independent stream per test: adding a test never changes another one."""
    return np.random.default_rng([SEED, zlib.crc32(name.encode())])
