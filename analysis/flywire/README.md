# FlyWire 783 structural extraction

Phase 5.13A extracts a right-side olfactory and mushroom-body subgraph from the adult female FlyWire connectome. It produces directed anatomical counts and transmitter evidence for a later model conversion. The live controller continues to use `brain/circuits/designed`.

## Inputs and reproduction

Use the existing D: analysis environment with Python 3.12 and PyArrow 26.0.1, from the repository root. All three input files are local. The verification folder and the default output must be new directories.

```powershell
$env:TEMP = (Resolve-Path .tmp).Path
$env:TMP = $env:TEMP
analysis\.venv\Scripts\python.exe -B -m unittest discover -s analysis/flywire -p 'test_*.py' -v
analysis\.venv\Scripts\python.exe -B analysis/flywire/extract.py
analysis\.venv\Scripts\python.exe -B analysis/flywire/extract.py --out data/flywire/derived-783-repeat
```

| Input under `data/flywire/` | Bytes | SHA-256 |
| --- | ---: | --- |
| `proofread_connections_783.feather` | 852,022,274 | `24f960ae3e7d4f8cd30db3b62e99fb5179cc3d1e76d8c155bfb441e9737d3faf` |
| `Supplemental_file1_neuron_annotations.tsv` | 31,720,298 | `b214970b55d2fbe0853bba536fdcb9e28730f4eb7ab06f600491df795da683cd` |
| `annotations_commit.txt` | 41 | `8f2fe18b3bb3b9996f0dbbe239c618177b72d769c04d801d81c5b74dc89a0f10` |

The Feather MD5 matched the published 783.0 file (`f48f972d262323a102aed49af1396b8a`). The TSV Git blob ID (`02e72f6c8161d3465f77fec0edf96c5d98027a9e`) and size matched the upstream tree at `a83b2776d60d5764cef36b927f5f9679c16c47a2`. That annotation revision documents root IDs for materialization 783. Of 138,639 connectivity endpoint IDs, 138,625 had matching annotations. The 139,248 annotation IDs were unique, and all 2,950 selected IDs occurred in the connectivity snapshot. A join across different materializations would need a verified ID mapping. [Zenodo release](https://zenodo.org/records/10676866) · [Pinned annotation table](https://github.com/flyconnectome/flywire_annotations/blob/a83b2776d60d5764cef36b927f5f9679c16c47a2/supplemental_files/Supplemental_file1_neuron_annotations.tsv) · [Pinned field definitions](https://github.com/flyconnectome/flywire_annotations/blob/a83b2776d60d5764cef36b927f5f9679c16c47a2/supplemental_files/README.md)

## Selection and aggregation

| Population | Exact annotation predicate | Right | Left | Historical right |
| --- | --- | ---: | ---: | ---: |
| PN | `cell_class=ALPN` and `cell_sub_class=uniglomerular` | 139 | 138 | 139 |
| KC | `cell_class=Kenyon_Cell` | 2,597 | 2,580 | 2,597 |
| APL | `cell_type=APL` | 1 | 1 | 1 |
| MBON | `cell_class=MBON` | 48 | 48 | 48 |
| DAN | `cell_class=DAN` | 165 | 166 | 165 |

These predicates gave disjoint populations. Four right `ALPN` annotations had no subclass and 201 were multiglomerular. Both sets fall outside the uniglomerular predicate. The DAN breakdown is 153 PAM, eight PPL1 and four PPL2. All selected cells are annotated as intrinsic, so `side=right` refers to the soma. No candidate was annotated `center` or `na`. Seven selected cells have segmentation outlier flags and three have biological outlier flags in the source. They remain included under the same taxonomy rule. [Schlegel et al. (2024)](https://doi.org/10.1038/s41586-024-07686-5) · [Pinned field definitions](https://github.com/flyconnectome/flywire_annotations/blob/a83b2776d60d5764cef36b927f5f9679c16c47a2/supplemental_files/README.md)

The exporter streams Arrow record batches and keeps sparse pair records. It retains all source neuropils for pairs between selected somata and preserves both endpoint IDs, direction and published counts. Each selected pair's rows are summed before applying `--min-synapses` (default 5, inclusive). There were 273,575 source rows for these pairs, with no duplicate pair-plus-neuropil keys. The raw selected rows remain available below the threshold. Neurons receive zero-based indices within their population in ascending numeric root-ID order, independent of file or batch ordering.

Side selection removes 8,733 pairs and 94,639 synapses at threshold 5 between the right selection and the corresponding left candidates. This includes 3,722 right-to-left and 5,011 left-to-right pairs. With threshold 1 those figures are 35,998 and 35,961 pairs respectively. The export still has 170 retained pairs with 2,886 synapses in left-labelled neuropils, reflecting the difference between soma side and synapse location. The cross-side counts cover the five candidate cohorts, and omit other input and output populations. The cut cannot preserve all bilateral integration or interactions with the rest of the brain. [Zenodo neuropil definitions](https://zenodo.org/records/10676866)

## Measured structure

| Minimum synapses per ordered pair | Directed pairs | Synapses |
| ---: | ---: | ---: |
| 1 | 223,777 | 589,724 |
| 5 | 25,159 | 321,240 |
| 10 | 13,667 | 245,851 |

At threshold 5, 36 neurons are isolated (35 DANs and one PN), and there are zero self-pairs. The threshold drops 198,618 pairs and 268,484 synapses relative to threshold 1, retaining 11.2% of pairs and 54.5% of synapses. This is a sparsification choice, and sparse or weak anatomical paths can still matter biologically.

The matrix shows directed **pairs / synapses** at threshold 5, with presynaptic groups on rows.

| From → to | PN | KC | APL | MBON | DAN |
| --- | ---: | ---: | ---: | ---: | ---: |
| PN | 202 / 2,780 | 9,846 / 135,837 | 96 / 1,889 | 3 / 39 | 13 / 233 |
| KC | 0 / 0 | 942 / 5,331 | 2,596 / 56,261 | 7,485 / 55,237 | 624 / 3,875 |
| APL | 83 / 1,623 | 2,586 / 45,106 | 0 / 0 | 23 / 865 | 26 / 271 |
| MBON | 0 / 0 | 2 / 13 | 19 / 964 | 160 / 4,512 | 146 / 1,762 |
| DAN | 19 / 176 | 72 / 402 | 30 / 688 | 182 / 3,336 | 4 / 40 |

The selected circuit includes PN→KC input, reciprocal KC–APL wiring, KC→MBON output and DAN contacts. It is a plausible anatomical starting point for mushroom-body learning. It omits the olfactory receptor input layer, most antennal-lobe circuitry, contralateral routing, external modulatory context and downstream motor pathways. The anatomical DAN→MBON and DAN→KC counts alone cannot identify which KC→MBON synapses are gated in each compartment. [Aso et al. (2014)](https://doi.org/10.7554/eLife.04577) · [Dorkenwald et al. (2024)](https://doi.org/10.1038/s41586-024-07558-y)

## Transmitter evidence and future model assumptions

- The Feather file provides six *means of predicted scores* per pair and neuropil, derived from presynapses. It does not contain individual scored synapses. The export preserves those means and uses `syn_count` to weight each present score when combining neuropil rows. `<score>_row_synapses` counts the synapses represented by rows with that score. It cannot recover how many individual synapses were scored within those rows. Missing scores remain blank. [Zenodo schema](https://zenodo.org/records/10676866) · [Eckstein et al. (2024)](https://doi.org/10.1016/j.cell.2024.03.016)
- `consistent` means all source rows supplied all six scores with the same unique top label. `conflicting` means complete rows disagree or have a top tie. `partial` means incomplete scores without a recorded conflict, and `missing` means no scores. At threshold 5 there were 24,083 consistent, 1,064 conflicting, 9 partial and 3 missing. Consistent top labels total 21,872 acetylcholine, 1,845 GABA, 336 dopamine, 26 glutamate and 4 serotonin. Octopamine had zero consistent top labels.
- The TSV's neuron-level prediction, confidence, curated label and source are preserved independently. All 2,597 selected KCs have `top_nt=dopamine`, while their curated fields contain acetylcholine. All 11,647 retained KC-origin pairs have consistent acetylcholine as their top row prediction in the published connectivity file. Eckstein et al. document systematic KC dopamine misclassification. Barnstedt et al. established cholinergic transmission at KC output synapses, and Liu and Davis established the GABAergic APL identity. A consistent model prediction still describes the evidence for that pair, including cases where it disagrees with cell-type evidence. [Eckstein et al. (2024)](https://doi.org/10.1016/j.cell.2024.03.016) · [Barnstedt et al. (2016)](https://doi.org/10.1016/j.neuron.2016.02.015) · [Liu and Davis (2009)](https://doi.org/10.1038/nn.2235)
- All 25,159 functional signs are unresolved. A later model may use supported pathway-specific cholinergic and GABAergic assumptions after reviewing receptor and target evidence. Glutamate has receptor-dependent effects, and dopamine requires a distinct compartment-specific plasticity model. Synapse counts have no established conversion to physiological weights. The Shiu et al. whole-brain model provides computational precedent for explicit modelling choices, independently of the anatomical source. [Liu and Wilson (2013)](https://doi.org/10.1073/pnas.1220560110) · [Shiu et al. (2024)](https://doi.org/10.1038/s41586-024-07763-9)

## Local export and Phase 5.13B

The ignored `data/flywire/derived-783/` contains `manifest.json`, `neurons.csv`, `connections.csv`, and `neuropil_rows.csv`. The manifest records source and output hashes, population flow, cross-side exclusions, threshold sensitivity, transmitter summaries and citation credits. The exporter checks the pinned inputs before parsing, rejects malformed structural rows, and publishes the completed folder only after writing it in full. The connectivity file has 16,847,997 source rows representing 54,492,922 synapses. One extraction took 30.4 seconds and peaked at 369.1 MiB of process working set on the Windows development machine.

Zenodo labels the release CC BY 4.0. FlyWire's public-release guidelines specify CC BY-NC 4.0. This project follows the more conservative noncommercial terms and keeps the derived exports local until redistribution terms are confirmed. The manifest carries the consortium, wiring, annotation revision and transmitter credits. The two data notices describe datasets and do not grant a license to FlyBot source code. [Zenodo rights](https://zenodo.org/records/10676866) · [FlyWire usage guidelines](https://join.flywire.ai/guidelines) · [Pinned annotation credits](https://github.com/flyconnectome/flywire_annotations/blob/a83b2776d60d5764cef36b927f5f9679c16c47a2/README.md#how-to-cite)

Phase 5.13B should consume the evidence through a separate offline converter to the [existing runtime circuit format](../../brain/README.md#circuit-file-format-version-1). It needs explicit design decisions for LIF dynamics and pathway gains, the robot's odour-to-PN encoding, the MBON-to-wheel decoding, and the robot reward/punishment-to-DAN assignments. Review compartment-resolved modulation and polarity handling before the converter accepts edges with unresolved signs. These model choices are separate from the released anatomical connectivity and transmitter evidence. Benchmark and verify the optional circuit locally before awake lockstep behavioural comparisons under an approved protocol.
