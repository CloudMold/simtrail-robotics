# Use a qualified software release in a unit dossier

先以发布摘要归档软件成绩，再用实机导出的部署清单核对序列号、固件、运行配置、推理模型修订、工具目录和构建摘要。实机尚未到场时，可先复核软件得分，整机保留待证。本页最后一节的命令可离线复现版本一致、错版、缺件和原件被改四种情况。

A tool-contract station records the replayable score for one software release. An installation station records what one physical unit actually runs. An exact match between these records lets the unit dossier use the release score. This check measures the structure of returned tool calls. Physical operation is evaluated by the hardware stations.

## 1. Archive the software result

From the evidence directory, use the frozen registration, the independently retained registration SHA-256, and the local capture that links the original requests and responses.

```sh
simtrail tool-contract station-plan --registration registration.json \
  --expect-registration-sha256 "$REGISTRATION_SHA" --evidence-root . --out stage.json
simtrail tool-contract receive --registration registration.json \
  --expect-registration-sha256 "$REGISTRATION_SHA" --evidence-root . \
  --station-plan stage.json --capture capture-manifest.json --out station-capture.json
simtrail intake run station-capture.json --plan stage.json --evidence-root . --db release.sqlite
```

The station serial is the software release identity SHA-256. The station firmware field contains the tested software version. The identity includes the target robot model, inference model revision, software version, tool catalogue digest, runtime configuration revision and digest, and original release artifact digest. The station policy separately freezes the suite, every registered case and its rules, the score threshold, and associated evidence. A short suite cannot replace a larger frozen suite on the same build.

Create the dossier requirement from the same station plan. Use its release digest as the evidence unit ID and pass the tested software version literally.

```sh
simtrail dossier station-rows release stage.json --prefix runtime \
  --evidence-unit-id "$RELEASE_SHA" --firmware "$SOFTWARE_VERSION" \
  --owner "Release engineer" --next-action "Check the original tool responses and deployment export." \
  --out software-rows.json
```

In `stations.json`, point `release` to the operator-selected `release.sqlite` and evidence directory. A dossier without a physical serial can show the verified release score as **EVIDENCE_ONLY**. A physical dossier uses a `software-release` requirement with `scope: "release"`. Counts remain separate from hardware, digital-design and synthetic results.

## 2. Freeze the intended release and record the observed deployment

Add the expected `software_release_identity_sha256` to the **approved as-built configuration** before freezing that file's SHA-256. Include the config check as the dossier's existing `configuration_requirement_id` and use exact firmware for the physical unit. The config can retain a null release pin while engineering decides which build to install.

Run the ordinary as-built workflow. With the release field present, the worksheet includes an `installed_software` field. Fill it with the relative path to the original machine export for this installation run. Use the actual on-device readings. Copying values from the benchmark result would only repeat the expected configuration.

```sh
simtrail dossier fit-worksheet expected-config.json --source hardware \
  --expect-configuration-sha256 "$CONFIG_SHA" --evidence-root . --out worksheet.json
# Fill the serial, firmware, physical placements, photos and installed_software path.
simtrail dossier fit-record worksheet.json --expect-configuration-sha256 "$CONFIG_SHA" \
  --evidence-root . --out installation.json
```

The on-device readback format is shown below. Replace placeholders with actual observed values. The inner configuration digest describes the software runtime configuration. The outer configuration identifies the physical assembly. Use a timezone-aware observation time within the same installation run, no later than the final installation record.

```json
{
  "schema": "simtrail.installed-software/1",
  "source": "hardware",
  "model": "<robot model>",
  "hardware_revision": "<physical revision>",
  "configuration": "<assembly configuration>",
  "unit_id": "<serial>",
  "firmware": "<installed firmware>",
  "run_id": "<installation run>",
  "recorded_at": "<ISO timestamp with offset>",
  "release": {
    "source": "software-release",
    "model": "<robot model>",
    "model_revision": "<deployed inference model revision>",
    "software_version": "<installed software version>",
    "catalogue_sha256": "<installed tool catalogue digest>",
    "configuration_revision": "<runtime configuration revision>",
    "configuration_sha256": "<runtime configuration digest>",
    "release_artifact_sha256": "<installed release artifact digest>"
  }
}
```

File the installation using the normal hardware station and review the unit dossier. The evaluator reopens the readback, checks its SHA-256, serial, installation run, firmware and assembly identity, then recomputes the release digest from the observed fields. The evidence is a documented device export. Its provenance depends on the actual deployment/readback process.

## 3. Reproduce the decisions locally

```sh
uv run --locked --python 3.11 python -m pytest -q tests/test_tool_contract_station.py
```

The integration fixtures exercise the ordinary CLI and use fictional files. They check a complete 100-case release against a 3-case substitute, then vary the deployment while retaining the same product name and firmware string.

| Evidence available | Unit review |
| --- | --- |
| Verified release; matching installed binary, inference revision, runtime config and catalogue; independent physical configuration check passes | The release requirement can contribute to readiness for human review. |
| Verified release and no device readback | The release's score remains inspectable. Its applicability to this unit is inconclusive. |
| Readback bound to this unit with a different catalogue, deployed model revision, release binary or runtime configuration | The as-built configuration check fails. The old release score cannot clear this unit's software requirement. |
| Readback belongs to another unit/run, or the indexed file has changed | Installation evidence is inconclusive. |
| No frozen release artifact or missing requested responses | The submitted counts remain visible. A partial set cannot establish a passing release. |

Pre-existing as-built configurations without a software-release pin retain their physical-slot checks. A new software requirement needs a new approved configuration and a matching installation observation.
