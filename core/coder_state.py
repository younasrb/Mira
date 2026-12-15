"""Shared flags for the coder plugin and its stop command."""
import threading

CANCEL = threading.Event()      # set by "stop coding", checked between steps
RUNNING = threading.Lock()      # one coding task at a time
