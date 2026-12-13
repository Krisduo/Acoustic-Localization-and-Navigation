# P0-3 logger validation — 2026-10-15

NEW: all generated inputs and CSV artifacts cited here are **SYNTHETIC TEST ONLY**.
They are not ultrasonic experiment results.

## Source and scope audit

- Read the handoff, `P03_ACQUISITION.md`, and the actual logger/UI/bridge sources.
- No applicable `AGENTS.md` exists from the workspace root through
  `host_app/slot_system_ui`.
- `GatewayBridge.cpp`, TOF/LS logic, `valid_mask`, Anchor mapping, Health formulas,
  hardware timing, and the wire protocol were not changed.
- `main.cpp` constructs `ExperimentLog` after `MainWindow`, so the observer is destroyed
  first; `CsvSink` then drains and joins its writer thread.
- Manual event rows now wait for writer-side `QFile::flush()` acknowledgment. TOF,
  position, sound-speed and status callbacks remain asynchronous.
- The fixed event order is enforced. Wrong/repeated keys are consumed, warned, and not
  recorded. QLineEdit focus, modifiers and auto-repeat do not generate events.
- Disk open/write/flush and queue overflow remain fatal and explicit. `QFile::flush()`
  is not fsync/FlushFileBuffers and therefore is not a power-loss guarantee.

## Toolchain/build result

The moved Windows Qt 6 kit was not visible in this environment. Searches found no
`qmake6`, `qmake.exe`, Qt 6 headers/libraries, `g++.exe`, or `mingw32-make.exe`.
The only available kit was:

```text
/usr/bin/qmake -> Qt 5.15.13
g++ 13.3.0 (Linux x86_64)
```

An independent production build directory was regenerated at
`/tmp/p03_prod_qt5_final`. The build stopped in unchanged `MapView.cpp` because
`QMouseEvent::position()` is a Qt 6 API. `main.cpp`, including `ExperimentLog.h`,
compiled separately without warnings. No Qt package was installed and MapView was not
modified to accommodate the wrong kit.

The standalone logger/replay target was independently generated at
`/tmp/p03_logger_test_build` and compiled/linked successfully. This target intentionally
does not compile MapView; it validates the real logger, writer and GatewayBridge under
the available Qt runtime, not the production Qt 6 GUI binary.

To finish the production build, provide or expose the moved Qt 6 kit containing the
matching `bin/qmake.exe`, MinGW `bin/g++.exe`, and `bin/mingw32-make.exe`, then regenerate
a new shadow build rather than reusing the old E: Makefiles.

## Runtime results

### Complete/two-run/flush test

Final artifact session:
`p03_test_artifacts/SYNTHETIC_final_complete/p03_logs/eb4ec711-a5c6-4f83-b70e-3eff583f6967`

- One process/session, two distinct run UUIDs.
- Run 1: seven accepted events and 2,000 TOF rows.
- Run 2: seven accepted events and one TOF row.
- A pre-start marker and a duplicate stage marker were rejected; QLineEdit, modifier,
  and auto-repeat S presses did not start a run.
- Destruction immediately after the workload retained all 2,001 TOF rows, 14 events,
  one position row and three status rows.
- Both normal and `python -O` validator runs passed exact schema, event mapping,
  monotonic time, run bounds, unknown-field emptiness and CSV quoting checks.
- `waveform_index.csv` contains exactly one header line and no data rows.

### Exit without RUN_END

Artifact session:
`p03_test_artifacts/SYNTHETIC_incomplete/p03_logs/237613be-dc5c-47c8-840e-455338ba11bf`

Closing after S, one TOF, and L retained two event rows and the TOF row. The validator
returned exit code 1 with an event-sequence failure. No synthetic RUN_END was inserted.

### Same-input observer A/B replay

Passing artifact session:
`p03_test_artifacts/SYNTHETIC_replay_pass/p03_logs/a7833e5d-f327-4d8a-8b2b-68c5b001da4a`

The same legal TCP byte fixture was sent through current GatewayBridge once without
ExperimentLog and once with it. Outputs were bit-identical:

```text
TOF node=258 anchor=2 logical=1   valid_mask=13 bits=0x4100e076
TOF node=258 anchor=4 logical=255 valid_mask=5  bits=0x41480000
POS node=258 x=0x3fa00000 y=0xc0200000 z=0x3f400000
```

This proves observer non-interference for those current-parser inputs. It is not a
historical-binary baseline or real gateway capture. The pre-change Windows executable
exists but cannot run on this Linux host (no Windows Qt runtime/Wine), so full historical
binary equivalence remains unproven.

An intentionally garbage-prefixed negative fixture exposed a pre-existing parser
framing weakness: without a magic/checksum, a plausible byte alignment can be consumed
as a false frame. It is outside the authorized protocol scope and was not changed.
The passing A/B fixture contains only legal complete gateway frames.

## Formal acquisition procedure

1. Build with the relocated Qt 6 qmake and its matching MinGW compiler in a new shadow
   directory. Start the executable with a writable working directory.
2. Confirm Application Output prints a new `p03_logs/<session UUID>` and the NOT
   AVAILABLE declaration. Confirm the physical service-group addresses used for the
   operator labels BS1/BS2.
3. Connect to the gateway, click a non-editable area, and use unmodified, non-numpad
   keys. Press S, L, 1, 2, 3, 4, E in that exact order. After each key, confirm
   `P0-3 marker flushed: <name>` before changing the physical condition.
4. Hold each requested condition using an external timer. Do not infer or synthesize
   events from TOF, position, or Health. After E, S starts a new independent run.
5. Exit normally after E and run:

   `python check_p03_logs.py p03_logs/<session UUID>`

   A complete session must exit 0. If the app closed before E, preserve that directory;
   the checker should exit nonzero and the run must not be presented as complete.

## Timing/waveform gap and minimum future interface

Current timestamps are host GUI callback/key-dispatch times. They are not device sample
times, physical occlusion times, or UART upload times. GUI, TCP, gateway and radio delay
remain included. `cycle_id` is only a received-report counter.

`waveform_index.csv` is intentionally header-only. The minimum defensible alignment
extension is:

1. At the device sampling boundary, assign a boot-scoped monotonic
   `acquisition_event_id` (or cycle sequence) and capture `sample_start_tick` plus the
   tick frequency.
2. Export that same ID in both the waveform frame header and the corresponding raw-TOF
   report, along with physical Anchor ID, sample rate and sample count. Add a boot/session
   nonce or reset counter so wrap/reboot cannot silently join unrelated records.
3. Pass the fields unchanged through the gateway TCP message and extend
   `GatewayBridge::rawTofReported` (or add a versioned observation signal); add the same
   ID/tick fields to cycle and waveform index schemas.
4. Join waveform and TOF by device/boot/event ID, not host arrival time. If waveform and
   TOF originate on different unsynchronized devices, distribute a shared hardware event
   ID/trigger or establish an explicit clock mapping with measured uncertainty.

These interface/protocol changes require separate approval. UART batch-upload arrival
time must never be substituted for `sample_start_tick`.
