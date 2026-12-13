# P0-3 acquisition infrastructure

MODIFIED: P0-3/E2 labels remain host-side observers. USW2 adds versioned transport
metadata and PCM reception, but does not feed events or waveform data into algorithms.

## Build and operation

Build slot_system_ui.pro with Qt 6 Widgets/Network and its matching C++17 compiler.
Start the executable in a writable working directory. Each launch creates
`p03_logs/<UUID>/`; files use NewOnly and existing logs are never overwritten.
The startup schema checks and output path appear in Qt Creator Application Output.
Connect to the existing gateway as before. Click a non-editable area of the window.
Keys are application-local, case-insensitive without modifiers; auto-repeat is ignored.
Connection text fields intentionally do not trigger events while being edited.

Press s (new UUID run), l, 1, 2, 3, 4, e in that order. Hold each experimental
condition for approximately five minutes using an external timer. Events are never
generated automatically, including on shutdown. After e, s begins another run.
If the app closes without e, the incomplete run remains visible in the logs.
Operator note is currently empty; no automatic note or event inference is performed.
MODIFIED: out-of-order/repeated stage keys are rejected with an Application Output
warning and are not logged; repeat the expected key after correcting the operation.

## Schemas and provenance

event_log.csv exact header:
session_id,run_id,event_id,event_code,event_name,target_anchor,timestamp_monotonic_ns,timestamp_wall_iso8601,operator_note

cycle_log.csv header:
session_id,run_id,cycle_id,timestamp_monotonic_ns,timestamp_wall_iso8601,anchor_logical_id,anchor_physical_id,raw_valid,fresh,timeout,stale,tof_ms,range_m,sound_speed_m_s,mad_ms,jump_rate,innovation_m,risk_mad,risk_jump,risk_innovation,health_range,health_state,reason_bit,reject_mask,fusion_weight,used_anchor_mask,solver_used,position_x_m,position_y_m,node_addr,reported_valid_mask,timestamp_source,device_boot_id,measurement_id,device_tick_us,acoustic_slot,waveform_available

waveform_index.csv exact header:
session_id,run_id,waveform_frame_id,anchor_id,timestamp_monotonic_ns,timestamp_wall_iso8601,sample_rate_hz,sample_count,waveform_file,valid,device_boot_id,measurement_id,device_tick_us,acoustic_slot,timestamp_source,device_capture_drop,device_tx_drop,transport_packet_missing,crc_failures,host_rx_overflow,host_disk_queue_overflow,incomplete,detail

MODIFIED: USW2 complete waveforms are saved as signed PCM24LE under `waveforms/` and
indexed by device boot/measurement/BS/slot. `device_tick_us` is captured at BRAM
completion; the separate host timestamp is explicitly `host_complete_callback`.
Neither is claimed to be the first acoustic sample epoch. See `../../WAVE_STREAM_USW2.md`.

| Field | Existing source / meaning |
|---|---|
| session_id/run_id | new UUID per process / manually started run |
| event_id/code/name/target | EventLogger, fixed operator key table; BS1/BS2 are operator labels |
| timestamp_monotonic_ns | steady_clock at UI signal/key dispatch; process/host domain |
| timestamp_wall_iso8601 | currentDateTimeUtc, ISODateWithMs |
| cycle_id | counter per received rawTofReported; NOT a device cycle number |
| anchor_logical_id | found_idx, existing zero-based service-group index; blank for 255 |
| anchor_physical_id | bs_addr, unmodified decimal hardware address |
| raw_valid | 1 means decoder emitted a parsed report, not solver acceptance |
| tof_ms | rawTofReported.tof_ms, float round-trip precision, unmodified |
| node_addr | rawTofReported.node_addr |
| reported_valid_mask | original valid_mask, unchanged, separate from raw_valid |
| timestamp_source | host_callback |
| device_boot_id/measurement_id | USW2 device identity, blank for legacy packets |
| device_tick_us | BRAM-completion device time; not UART arrival or calibrated sample start |
| waveform_available | false at range-row write; join a later valid waveform-index row by ID |

NOT AVAILABLE IN CURRENT CODE at this host interface: fresh, timeout, stale,
range_m, mad_ms, jump_rate, innovation_m, risk_mad, risk_jump, risk_innovation,
health_range, health_state, reason_bit, reject_mask, fusion_weight, used_anchor_mask,
solver_used, and same-cycle position. These cells are empty, never reconstructed.
NONE is not substituted for an unknown reason. Sound speed is available as an
asynchronous gateway report but not a provably same-cycle value, so cycle field is empty.

position_log.csv preserves every positionReported(addr,x,y,z) independently, with
the same shared clock. status_log.csv stores logMessage text and rangingReported
BsSpeedEntry.bs_addr/speed; it is not an invented Health state machine.
No assumption equates logical index 0 with BS1; verify physical addresses against
the service group and operator setup before the experiment.

## Isolation, persistence, and timing

EventLogger accepts keys and timestamps only. CycleLogger accepts report values,
run identity and timestamps only. Run identity controls recording, never algorithms.
Qt connections are observers; original handlers and all firmware math are unchanged.
Logging uses a dedicated writer with an event-priority queue; every row is flushed.
Flush is QFile.flush, not a power-loss durability guarantee (no fsync/FlushFileBuffers).
There can be one in-progress cycle write before an event flush. No disk wait occurs
inside acquisition callbacks. MODIFIED: a manual key handler waits until its event
row has been written and QFile.flush has succeeded before printing "marker flushed";
this closes the normal queued-event exit window but still does not guarantee power-loss
durability. Acquisition rows remain asynchronous.
Queue overflow or disk failure is fatal and explicit, not silent sample dropping.
Graceful window exit drains queues and flushes through CsvSink destruction.

Both original reception and keyboard dispatch share the GUI event loop. Logging
adds bounded callback work but cannot guarantee zero timing perturbation. UI stalls
delay both timestamps; these are NOT hardware acquisition timestamps. No receiver
threads, hardware trigger, or synchronization protocol has been redesigned.

Compute delays by subtracting monotonic timestamps in the SAME session. Never use
frame count times period; never subtract steady_clock epochs across different hosts.
Nearest/asof matching must use node IDs, run IDs and explicit time tolerance.
Position packets are not guaranteed to correspond to the nearest TOF packet.
Unknown LoRa/gateway/GUI latency prevents strict physical-event timing claims.

## Validation and limitations

Run `python check_p03_logs.py p03_logs/<session>` after graceful exit. It checks CSV
widths, IDs, monotonic order, operator sequence, run bounds, anchors and nonempty cycles.
It fails incomplete/out-of-order runs; it never repairs or synthesizes events.
Startup checks are structural; actual run completeness is checked after collection.
MODIFIED: the validator uses explicit checks (also under python -O), exact schemas,
fixed event mappings, run bounds, and verifies unavailable cycle fields remain empty.

MODIFIED: `p03_logger_runtime_test.pro` is a standalone SYNTHETIC TEST ONLY target.
Its `complete` mode drives the actual Qt event filter and CsvSink through two runs and
checks destructor draining; `incomplete` verifies that closing without RUN_END retains
rows and is rejected by the validator; `replay` sends identical legal TCP gateway bytes
through GatewayBridge with and without ExperimentLog and compares TOF float bits,
positions, reported_valid_mask, node ID, physical Anchor ID and logical Anchor ID.
This is observer non-interference evidence for the current parser, not a historical
binary baseline, captured-hardware replay, firmware-algorithm test, or timing proof.

The production Qt 6 GUI build remains required. On the 2026-10-15 Linux validation
host, only Qt 5.15.13 qmake/g++ was visible: the logger test target compiled and ran,
but the production target correctly failed at existing Qt 6-only
`QMouseEvent::position()` calls. Do not patch MapView down to Qt 5 for this reason.

Run `python test_p03_schema.py` for five-row examples printed with full headers.
All example rows are SYNTHETIC TEST ONLY, not measurements. This checks schema and
the validator (including malformed-row rejection), not compiled logger execution.
