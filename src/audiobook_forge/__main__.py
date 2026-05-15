"""Allow `python -m audiobook_forge` invocation."""
from audiobook_forge.cli import main
import sys

sys.exit(main())
