#!/usr/bin/env python3
import os
from pathlib import Path
import sys
here=Path(__file__).resolve().parent
os.execv(str(here/'.venv/bin/python'),[str(here/'.venv/bin/python'),str(here/'local.py'),'prepare',*sys.argv[1:]])
