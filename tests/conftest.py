"""Tests for legacy behavior must be independent of the app running pytest."""
import os

# Some modules (notably factcheck) load the registry at import time.
for key in ('THINKTANK_HOST', 'CODEX_THREAD_ID', 'CLAUDECODE', 'PLUGIN_ROOT'):
    os.environ.pop(key, None)
