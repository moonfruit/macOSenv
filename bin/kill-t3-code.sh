#!/bin/bash
SIGNAL=${1:-TERM}
sudo launchctl kill "$SIGNAL" gui/501/moonfruit.t3code
