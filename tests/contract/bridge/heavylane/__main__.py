"""Se reemplaza por el binario de `HEAVYLANE_BIN`. El pid no cambia."""

import os
import sys

os.execv(os.environ["HEAVYLANE_BIN"], ["heavylane", *sys.argv[1:]])
