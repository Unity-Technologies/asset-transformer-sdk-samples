"""Run upa_optimise.py on your machine before you put it in a pipeline.

In Pipeline Automation the container initialises the SDK for the script. Here
this file does that (licence from AT_LICENSE_SERVER_* or a node-locked licence,
see .env.example), then calls the script's main() with the same arguments you
would put in the step's `parameters` field.

  python run_local.py                                  # SkidLoader sample model, medium, ratio 0.5
  python run_local.py --input-dir D:/models/pump --quality low --ratio 0.3
"""
import os
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))  # python/Windows
from shared.shared_utils.pixyz_utils import pixyz_init

import upa_optimise

if __name__ == "__main__":
    argv = sys.argv[1:]
    if "--input-dir" not in argv:
        argv += ["--input-dir", os.path.join(here, "..", "shared", "shared_models", "SkidLoaderSolidworks")]
    if "--output-dir" not in argv:
        argv += ["--output-dir", os.path.join(here, "_output")]
    pixyz_init.initPixyz()
    upa_optimise.main(argv)
