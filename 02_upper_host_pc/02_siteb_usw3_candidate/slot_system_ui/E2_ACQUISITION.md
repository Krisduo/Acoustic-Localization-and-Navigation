# E2 occlusion acquisition

NEW: E2 is an operator-labelled host-side acquisition mode. It observes existing
gateway signals and does not change TOF, ranging, position, waveform, anchor
mapping, sound speed, calibration, Health, protocol, or hardware timing.

## Start and operate

Build `slot_system_ui.pro` with the project's Qt 6 Widgets/Network kit and its
matching C++17 compiler. Start the executable from a writable working directory,
connect the gateway as usual, then click **开始 E2 采集**. Starting E2 creates
`ACQUISITION_START` and `ROUND_START` and begins the baseline timer.

While E2 is active, use either the visible buttons or unmodified number keys:

- `1`: after physically confirming the BS1 plate is in place, record
  `BLOCK_ON,BS1`.
- `2`: after physically confirming the BS2 plate is in place, record
  `BLOCK_ON,BS2`.
- `0`: after physically confirming the plate is fully removed, record
  `BLOCK_OFF` for the currently blocked anchor.

Auto-repeat and keys typed in connection text fields are ignored. A repeated block
key, `0` while already clear, the opposite anchor while one remains blocked, and an
anchor that does not match the displayed round plan produce no event and do not
reset the timer. Existing P0-3 digit keys retain their old meanings outside E2;
while E2 is active, P0-3 shortcuts are isolated so one physical action cannot label
both experiments.

The production phase threshold is 120 seconds. Expiry turns the phase prompt red,
beeps once, and continues acquisition. It never creates a block event, changes the
state, stops acquisition, or resets an algorithm. The displayed plans are:

- R1: clear, BS1 blocked, clear, BS2 blocked, clear.
- R2: clear, BS2 blocked, clear, BS1 blocked, clear.
- R3: same as R1.

After the final clear phase has reached 120 seconds, click **确认下一轮**. This
writes `ROUND_END` and the next `ROUND_START` only; it never writes an implicit
`BLOCK_ON/OFF`. After R3, click **结束 E2 采集**. Ending early is preserved as
`ROUND_END_INCOMPLETE`. Closing the application with E2 active adds
`ROUND_END_INCOMPLETE` and `ACQUISITION_END_ON_EXIT`, then drains the writer queue.

## Files and time meaning

Every process launch creates a new `p03_logs/<session UUID>/` directory. Files are
opened with `NewOnly`; reconnecting the gateway does not clear them. E2 writes:

`events.csv`:

```text
session_id,round_id,event_id,t_mono_ns,t_wall_iso,event,target_anchor,elapsed_s
```

Each CSV field is escaped by the common writer and every row is flushed. Disk/open,
write, flush, schema, or bounded-queue failures terminate with an explicit fatal
message rather than silently discarding data. Measurement callbacks remain
asynchronous; low-rate events have queue priority.

`t_mono_ns` and measurement `timestamp_monotonic_ns` use the same host
`steady_clock`. `elapsed_s` is calculated from `ACQUISITION_START`, not frame count.
`t_wall_iso` is UTC ISO-8601 with a `Z` timezone suffix for video lookup. These are
GUI callback/input observation times, not device sample times. UART batch upload
time must not be treated as waveform sample time. MODIFIED: USW2 now supplies a
device `measurement_id` and BRAM-completion `device_tick_us`; complete PCM24LE files
are indexed separately. The device tick is still not a calibrated first-sample epoch,
and waveform/event labels remain isolated from positioning and Health.

## Check after exit

Run:

```text
python check_e2_logs.py p03_logs/<session UUID>
```

The checker requires the complete R1/R2/R3 event sequence, contiguous event IDs,
monotonic event time, elapsed-time consistency, measurement rows in the same
session/run and the shared `host_callback` clock provenance. It deliberately fails
an incomplete experiment and never repairs or infers labels.

`p03_logger_runtime_test e2` is SYNTHETIC TEST ONLY. It uses a 300 ms threshold to
exercise reminders, invalid/repeated keys, all three rounds, continuing measurement
reception, explicit completion, and CSV checks quickly. Production construction
still uses the 120000 ms default. `e2-exit` verifies queue drain and explicit
incomplete-exit records.
