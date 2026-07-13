import sys

from ._single import acquire

# Before any heavy import: a duplicate launch must exit fast and silently
# (two instances would double-paste every dictation).
if not acquire():
    sys.exit(1)

from .app import main  # noqa: E402

sys.exit(main())
