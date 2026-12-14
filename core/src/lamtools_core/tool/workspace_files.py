"""Compatibility alias; workspace file execution lives in File & Library."""

import sys

from lamtools_core.file_library import workspace as _workspace

# Keep the same module object for plugins and older imports, not a second
# file-lock registry or an independently editable copy of the implementation.
sys.modules[__name__] = _workspace
