# Replay Commands

Run these commands from this package directory.

```bash
sha256sum -c SHA256SUMS
python3 replay_selected_summary.py
./replay_parent_equiv.sh
./replay_rf_grid.sh
python3 activity/replay_toggle.py
python3 activity/replay_toggle_aa.py
python3 -m json.tool cv32e40p_register_file_ff_readmask_generate_mux_zero_manifest.json >/dev/null
```

Clean Kairos PRs #99 and #100 add the Rust authority contract and direct
`kairos.checked_equiv_replay_closure.v1` consumer, respectively. The command
below passed on that proposed stack, but is not an on-main/customer acceptance
claim until both PRs merge and their review gates close:

```bash
kairos verify cv32e40p_register_file_ff_readmask_generate_mux_zero_manifest.json \
  --json --timeout-sec 240 --out /tmp/cv32-readmask-generate-mux-zero-replay
```

Optional tool overrides:

```bash
export OSS_CAD_SUITE_ROOT=/path/to/oss-cad-suite
```

The selected-flow summary replays the packaged split-parent reports. The
parent-equivalence and RF-grid commands recompute the proof receipts from
checked-in package files. The activity commands recompute alias-safe VCD toggle
counts using the upstream simulation clock-gate model checked into this package.
On the #99/#100 stack, the command verifies the manifest-declared source hashes,
exact top modules, and empty dependency/include/define inventories; seals the
captured sources; and reruns the parent equivalence proof and generated negative
control with the pinned Yosys closure. Rust grants the final verdict only after
both legs and their emitted `$equiv` inventories satisfy the bound contract.
