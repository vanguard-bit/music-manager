#!/usr/bin/env python3
import os
import sys

# Adjust PYTHONPATH so imports work perfectly from root
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

def main():
    from music_manager.mobile_server import start_listeners
    try:
        start_listeners(port=16969)
    except KeyboardInterrupt:
        sys.exit(0)

if __name__ == "__main__":
    main()
