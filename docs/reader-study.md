# Would a second inspector choose the same frame?

Two people watch the same recording in separate sessions. Each marks the first frame that shows the stimulus and the first that shows the response. SimTrail reports how much the elapsed time changes when one person reads again or a second person reads the same event. This helps isolate the human reading step before a physical acceptance trial.

To try a fictional slider first, run `uv run --locked --python 3.11 python examples/reader-study/generate.py /tmp/slider-readings` from a fresh checkout. Choose a new output directory. The generator includes the visible clips, four independent packet assignments and four **simulated** responses. Open a blind packet before looking at the answers. [Example walkthrough](../examples/reader-study/README.md)

## Prepare a study

1. Record both visible events in the same camera view. Write an observable definition of each event. For example, a cue LED first lights up and a marker first clears a fixed line. Start recording before either change. Keep the camera setup and viewing conditions with the study. This protocol measures **visually observable events**. Sound onset or an electrical trigger requires an appropriate synchronized detector.
2. Import your source recordings with the [local video importer](quality-video.md), or prepare the native timestamped grayscale sequences described below. Give the study a separate directory. Use pseudonyms for readers. Freeze the sequence files, identities, event definitions and deadline before issuing the first packet.
3. From the directory below, generate the plan. Replace paths and the example threshold with your selected files and an approved criterion. The hardware, fixture, firmware, unit and source fields must match across all cases.

```sh
simtrail readers plan clip-a/sequence.json clip-b/sequence.json \
  --evidence-root . --study-id bench-reading-01 --reader op-a --reader op-b --rounds 2 \
  --stimulus-definition 'First frame in which the cue LED is lit' \
  --response-definition 'First frame in which the marker clears the fixed line' \
  --deadline-ms 250 --out study.json
```

`simtrail.frame-sequence/1` stores a monotonic nanosecond timestamp and actual 8-bit grayscale pixel bytes for every frame. File identities are declared by the station. The study freezes each file digest. An export with video provenance requires the retained local video bundle for verification. The tool rejects overlapping excerpts of the same source video and duplicate visible sequences. A marked onset without any pixel change from its previous frame stays inconclusive. Use a visually distinguishable change at the retained grayscale resolution.

## Read independently and compare

Make one offline HTML file for each reader and round. Repeat the command with the other reader and round numbers. Distribute only each person's current packet. The study owner keeps the plan, full evidence set and previous answers. Space sessions apart and avoid discussing marks until all answers have been collected. The software can check assignment identities and evidence. Personnel independence and working conditions are established at the bench.

```sh
simtrail readers packet --plan study.json --reader op-a --round 1 --out op-a-round1.html
```

Open the HTML locally. Review the clip, select the two onset frames, and export the annotation JSON. If the event cannot be seen, retain that case as unreadable. When comparing, include the four separately exported JSON files. You can also compare partial results to see what is still missing.

```sh
simtrail readers compare --plan study.json op-a-1.json op-a-2.json op-b-1.json op-b-2.json \
  --format html --out reading-report.html
simtrail readers compare --plan study.json op-a-1.json op-a-2.json op-b-1.json op-b-2.json \
  --out reading-report.json
```

All three commands use new output filenames. A successful comparison command means the report was generated. Read the coverage, individual intervals and disagreements to interpret it.

## Interpret a borderline reading

Suppose the cue first appears at 100 ms and the marker first moves at 350 ms, with 20 ms between adjacent frames. Subtracting the two first-visible timestamps gives **250 ms**. Each onset could have occurred since its preceding frame. The conservative range is **230–270 ms**, so a 250 ms acceptance deadline cannot be decided from that reading. Two people can pick identical frames and still have insufficient timing resolution.

- **Within reader** shows the range between that reader's point estimates on the same clip. **Between readers** shows the largest paired difference across their comparable rounds. Each number includes its coverage. Missing pairs have no numeric spread.
- An explicit PASS/FAIL conflict on the same clip calls for review of the event definition, camera angle and raw footage. A range straddling the threshold calls for better time resolution or a separate timestamped reference.
- This experiment holds the recording fixed. It cannot measure variation between physical robot trials, systematic camera delay, accuracy against a calibrated reference or factory false-accept rates. Use fresh real trials to validate the complete station.
