LEGACY OFFLINE CAPTURE (MODIFIED documentation 2026-10-21)

This application is the historical 240-frame ASCII batch dumper.  It stops the
measurement timer, disables exceptions, transmits the complete capture, and then
loops forever.  Do not flash it for simultaneous ranging + waveform experiments.

The combined, measurement-priority USW2 implementation is in:
  system_mobile_positioning/vitis/Node

The legacy source and recorded data are intentionally retained as provenance; they
were not silently rewritten into a different positioning firmware.
