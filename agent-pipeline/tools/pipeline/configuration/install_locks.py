"""The two lock files, in the pipeline home, through which an install sync and the running drivers of every project take turns (install_gate.py).
scripts/sync-claude-config.sh names the same files."""

INSTALL_MANIFEST = ".provision-manifest"  # written by every sync: a pipeline home without it is a checkout, no sync writes it and no lock is used there
INSTALL_GATE_LOCK = ".install-gate.lock"  # held shared by a driver while it uses the installed tools, exclusive by a sync while it writes them
INSTALL_REQUEST_LOCK = ".install-request.lock"  # held exclusive by a sync from the moment it waits until it is done: the drivers stop at their next safe point
INSTALL_SYNC_REEXEC = "install-sync"  # REEXEC_ENV value of a restart that lets a waiting sync in; never equal to a merge sha
