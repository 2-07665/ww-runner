"""ok-ww's own config, minus the WGC_HDR capture method. Runs inside ok-ww, not ww-runner.

Used as ``python -m ok run_task <Task> -e -c wwrunner_okww_config:config`` with ok-ww's
folder as the working directory. ok-ww tries WGC_HDR whenever plain WGC is slow to give
its first frame, even on an SDR screen, and HDR capture changes the colors its tasks read.
"""

from config import config as _okww_config  # ok-wuthering-waves/config.py

config = dict(_okww_config)
if isinstance(config.get("windows"), dict):
    _windows = dict(config["windows"])
    _methods = _windows.get("capture_method")
    if isinstance(_methods, list):
        _sdr = [method for method in _methods if method != "WGC_HDR"]
        if _sdr:  # never leave ok-ww with no capture method at all
            _windows["capture_method"] = _sdr
    config["windows"] = _windows
