# Import a real video into a blinded frame study

A reviewer can mark the first visible stimulus and first visible response in a local recording. SimTrail extracts grayscale images and keeps each frame's presentation timestamp. A phone recording with unequal frame intervals keeps those intervals throughout review. The import runs entirely on your workstation using a local FFmpeg executable. It accepts local MP4/MOV and Matroska/WebM containers with a supported video codec.

## Record the identity at acquisition

Save a file such as `acquisition.json`. Use your actual unit, firmware, fixture revisions and case ID. The clock ID identifies the recording time base. Record how the camera observed the events and preserve any independent calibration in your acquisition record.

```json
{
  "schema": "simtrail.video-acquisition/1",
  "source": "hardware",
  "unit_id": "unit-07",
  "hardware_revision": "B",
  "firmware": "1.4.2",
  "fixture_id": "camera-station",
  "fixture_revision": "2",
  "case_id": "response-trial-04",
  "clock_id": "camera-stream-1"
}
```

Use `synthetic` as the source when the recording was generated. Identity labels come from the operator. Matching the source digest proves which recording was reviewed. Independently establishing which physical unit appears in it requires evidence from acquisition.

A registered batch also requires a `batch_binding` object in the acquisition metadata. Set `run_id` to the frozen registration's run ID and `registration_sha256` to the SHA-256 of the exact registration file recorded separately before capture. The importer carries both values into the frame sequence and video index. Unregistered imports remain available for standalone reader studies. A batch replay can verify this binding and the original video bytes. An operator can enter acquisition labels or re-import a previous recording, so proving when it was recorded and which unit was present still needs independent station evidence.

## Import a contiguous clip

```sh
simtrail video import original.mp4 --metadata acquisition.json --out unit-07-clip \
  --start-frame 60 --end-frame 180 --max-side 256
```

- Select the first video stream, excluding cover art. Frame indices start at zero in decoded presentation order. This example retains indices 60 through 179. Omitting the bounds selects the available stream from frame zero. An explicit end beyond the recording fails.
- `--max-side` defaults to 256 pixels. FFmpeg preserves the aspect ratio while reducing the longest image dimension, applies display rotation, and converts to grayscale. Each PNG and its blind-reader frame contain identical pixels.
- The output directory must be new. The importer copies the complete source into it. The parent directory must already exist. The input ceiling is 128 MiB. The selected clip must contain 3–1,200 frames and fit within 20 MiB of decoded grayscale pixels. Input frames are limited to 8,388,608 pixels. Each decode has a 90-second deadline. Shorten the crop or reduce `--max-side` if the selected frames exceed the export budget.
- Use the printed `sequence_sha256` as the frozen case digest in your reader study. Save the printed `index_sha256` separately in the frozen study record when importing. It binds the acquisition labels, source bytes, crop and frame mapping. A later substitution of the whole bundle is detectable with this digest. When a frozen video-backed sequence is used by the reader study, the study replays its bundle and verifies both the sequence and index digests.

## Replay the evidence

```sh
simtrail video verify unit-07-clip --expect-index-sha256 "$FROZEN_INDEX_SHA256"
```

The verifier re-decodes the retained source, reconstructs the time base, original frame indices, PTS, pixels and PNGs, and checks the stored index and sequence byte for byte. Without the optional frozen digest, the command checks internal consistency. Keep all files together for a later audit. Use the same FFmpeg build when precise pixel reproducibility matters across machines.

| Bundle entry | Contents |
| --- | --- |
| `source.video` | Complete, byte-identical recording, including material outside the crop and any audio. Access should follow the original recording's permissions. |
| `index.json` | Source SHA-256, original presentation timestamps, time base, selected range, frame-size settings, acquisition labels and per-image hashes. |
| `frames/00000060.png` etc. | Lossless grayscale renders named by zero-based frame index in the original recording. |
| `sequence.json` | Self-contained `simtrail.frame-sequence/1` used by the blind reader. Includes the digest and relative filename of the video index. Use the study's blinded reader packets for operator scoring. |

The time base is a rational number of seconds per timestamp tick. The blind sequence begins at zero for the first selected frame. Later values use `(pts − first_pts) × time_base × 1,000,000,000`, rounded to the nearest nanosecond. The index retains the original signed integer PTS for every frame. In a generated variable-rate fixture the selected frames had timestamps of 80, 240 and 280 milliseconds. Review used 0, 160 and 200 milliseconds. The importer checks frame hashes emitted with those timestamps against the pixels it exports.

## What video evidence establishes

The recording can show the interval between two visible events and whether different reviewers select the same frames. A camera may have missed an event between exposures. Rolling shutter, display pipelines, variable exposure, previous transcodes and camera-clock drift can affect the physical interpretation. A PTS is a media presentation time. A physical timing claim requires an independently justified clock, synchronization and uncertainty appropriate for that requirement.

The CLI returns 0 for success and 2 for an invalid input, mismatched replay, missing FFmpeg or limit violation. Python callers can use `simtrail.quality_video.verify_bundle(path, expected_index_sha256=...)`; it returns the verified source, index and sequence SHA-256 plus the frame count.
