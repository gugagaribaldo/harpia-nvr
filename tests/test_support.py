"""Point the server at throwaway directories before any test imports it.

Imported first by every test module so no test reads or writes the real
/data or /recordings directories (or C:\\data on a developer machine).
"""

import atexit
import os
import shutil
import tempfile

if "HARPIA_NVR_TEST_ROOT" not in os.environ:
    _root = tempfile.mkdtemp(prefix="harpia-nvr-tests-")
    os.environ["HARPIA_NVR_TEST_ROOT"] = _root
    os.environ["NVR_DATA_DIR"] = os.path.join(_root, "data")
    os.environ["NVR_RECORDINGS_DIR"] = os.path.join(_root, "recordings")
    os.environ.pop("NVR_SECRET_KEY", None)
    os.environ.pop("NVR_SECRET_KEY_FILE", None)
    atexit.register(shutil.rmtree, _root, ignore_errors=True)
