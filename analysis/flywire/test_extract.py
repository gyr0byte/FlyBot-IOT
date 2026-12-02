"""Extract a small directed graph with the release schema and exact integer IDs."""

import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pyarrow as pa
import pyarrow.ipc as ipc

from analysis.flywire import extract


ROOT = 2**53 + 100
PN, KC, APL, MBON, DAN, LEFT_KC, CENTER_DAN, OTHER, SECOND_KC = range(ROOT, ROOT + 9)
ACH = (0.01, 0.90, 0.05, 0.01, 0.02, 0.01)
GABA = (0.90, 0.01, 0.05, 0.01, 0.02, 0.01)
DA = (0.01, 0.01, 0.05, 0.01, 0.02, 0.90)
MISSING = (None,) * 6
PARTIAL = (0.5, None, None, None, None, None)


def annotation(root, cell_class, side="right", **labels):
    return {"root_id": root, **dict.fromkeys(extract.ANNOTATION_FIELDS, ""),
            "side": side, "cell_class": cell_class, **labels}


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


class FlyWireExtractionTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.annotations = self.root / extract.ANNOTATIONS
        self.connections = self.root / extract.CONNECTIVITY
        self.revision = self.root / extract.REVISION_FILE
        self.revision.write_text(extract.ANNOTATION_REVISION + "\n", encoding="ascii")
        self.nodes = [
            annotation(SECOND_KC, "Kenyon_Cell"),
            annotation(PN, "ALPN", cell_sub_class="uniglomerular"),
            annotation(KC, "Kenyon_Cell", top_nt="dopamine", known_nt="acetylcholine", known_nt_source="fixture"),
            annotation(APL, "MBIN", cell_type="APL"), annotation(MBON, "MBON"), annotation(DAN, "DAN"),
            annotation(LEFT_KC, "Kenyon_Cell", "left"), annotation(CENTER_DAN, "DAN", "center"),
            annotation(OTHER, "ALPN", cell_sub_class="multiglomerular"),
        ]
        self.rows = [
            (PN, KC, "CA_R", 3, *ACH), (KC, PN, "CA_R", 4, *ACH),
            (PN, SECOND_KC, "CA_R", 2, *ACH), (MBON, KC, "CA_R", 5, *MISSING),
            (APL, KC, "CA_R", 5, *PARTIAL), (DAN, MBON, "MB_R", 5, *DA),
            (KC, KC, "MB_R", 5, *ACH), (PN, LEFT_KC, "CA_L", 7, *ACH),
            (LEFT_KC, PN, "CA_R", 2, *ACH), (CENTER_DAN, PN, "CA_R", 5, *DA),
            (OTHER, PN, "AL_R", 9, *ACH), (PN, KC, "CA_L", 2, *GABA),
            (PN, SECOND_KC, "CA_L", 3, *ACH),
        ]
        self.write_annotations(self.nodes)
        self.write_connections(self.rows)

    def write_annotations(self, rows):
        with self.annotations.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, ("root_id", *extract.ANNOTATION_FIELDS), delimiter="\t")
            writer.writeheader()
            writer.writerows(rows)

    def write_connections(self, rows):
        schema = pa.schema(list(extract.SOURCE_SCHEMA.items()))
        with ipc.new_file(str(self.connections), schema) as writer:
            for start in range(0, len(rows), 2):
                columns = zip(*rows[start:start + 2])
                writer.write_batch(pa.record_batch([list(col) for col in columns], schema=schema))

    def export(self, destination="output", minimum=5):
        # The production checksum gates still run, against this fixture's expected fingerprints.
        with patch.multiple(extract,
                            CONNECTIVITY_MD5=extract.fingerprints(self.connections, md5=True)["md5"],
                            ANNOTATION_BLOB=extract.fingerprints(self.annotations, git_blob=True)["git_blob_sha1"]):
            return extract.export(self.root, self.root / destination, minimum)

    def test_directed_aggregation_threshold_and_source_metadata(self):
        self.export()
        result = self.root / "output"
        rows = read_csv(result / "connections.csv")
        edges = {(int(row["pre_root_id"]), int(row["post_root_id"])): row for row in rows}
        self.assertEqual(len(rows), len(edges))
        self.assertEqual(edges[PN, KC]["syn_count"], "5")
        self.assertEqual(edges[PN, KC]["source_rows"], "2")
        self.assertEqual(edges[PN, KC]["neuropil_count"], "2")
        self.assertNotIn((KC, PN), edges)
        raw = read_csv(result / "neuropil_rows.csv")
        self.assertTrue(any(int(row["pre_pt_root_id"]) == KC and int(row["post_pt_root_id"]) == PN for row in raw))
        self.assertTrue(any(row["neuropil"] == "CA_L" for row in raw))
        nodes = {int(row["root_id"]): row for row in read_csv(result / "neurons.csv")}
        self.assertEqual(set(nodes), {PN, KC, SECOND_KC, APL, MBON, DAN})
        self.assertEqual(nodes[KC]["index"], "0")
        self.assertEqual(nodes[SECOND_KC]["index"], "1")
        self.assertEqual(nodes[KC]["top_nt"], "dopamine")
        self.assertEqual(nodes[KC]["known_nt"], "acetylcholine")
        for (pre, post), edge in edges.items():
            self.assertEqual((edge["pre_index"], edge["pre_population"]), (nodes[pre]["index"], nodes[pre]["population"]))
            self.assertEqual((edge["post_index"], edge["post_population"]), (nodes[post]["index"], nodes[post]["population"]))
        manifest = json.loads((result / "manifest.json").read_text(encoding="utf-8"))
        stats = manifest["statistics"]
        self.assertEqual(stats["thresholds"]["1"], {"pairs": 7, "synapses": 34})
        self.assertEqual(stats["thresholds"]["5"], {"pairs": 6, "synapses": 30})
        self.assertEqual(stats["population_matrix"]["PN->KC"], {"pairs": 2, "synapses": 10})
        self.assertEqual(stats["self_connections"], {"pairs": 1, "synapses": 5})
        self.assertEqual(stats["cross_side_candidate_edges"]["other_to_right"]["1"], {"pairs": 2, "synapses": 7})
        self.assertEqual(stats["cross_side_candidate_edges"]["other_to_right"]["5"], {"pairs": 1, "synapses": 5})
        self.assertEqual(stats["candidate_counts_by_side"]["center"], {"DAN": 1})
        self.assertEqual(manifest["source"]["materialization"], 783)
        self.assertEqual(manifest["source"]["annotation_commit"], extract.ANNOTATION_REVISION)
        self.assertEqual(manifest["source"]["files"][extract.ANNOTATIONS]["sha256"],
                         hashlib.sha256(self.annotations.read_bytes()).hexdigest())
        self.assertEqual(manifest["outputs"]["connections.csv"]["sha256"],
                         hashlib.sha256((result / "connections.csv").read_bytes()).hexdigest())

    def test_preserves_predictions_separately_from_functional_sign(self):
        self.export()
        edges = {(int(row["pre_root_id"]), int(row["post_root_id"])): row
                 for row in read_csv(self.root / "output" / "connections.csv")}
        conflict = edges[PN, KC]
        self.assertEqual(conflict["prediction_status"], "conflicting")
        self.assertEqual(conflict["consistent_row_top"], "")
        self.assertAlmostEqual(float(conflict["ach_avg"]), (3 * ACH[1] + 2 * GABA[1]) / 5)
        self.assertEqual(conflict["ach_avg_row_synapses"], "5")
        self.assertEqual(edges[MBON, KC]["prediction_status"], "missing")
        self.assertEqual(edges[MBON, KC]["da_avg"], "")
        self.assertEqual(edges[APL, KC]["prediction_status"], "partial")
        self.assertEqual(edges[APL, KC]["gaba_avg"], "0.5")
        self.assertEqual(edges[APL, KC]["ach_avg_row_synapses"], "0")
        self.assertEqual(edges[DAN, MBON]["consistent_row_top"], "dopamine")
        self.assertEqual({edge["functional_sign"] for edge in edges.values()}, {"unresolved"})

    def test_outputs_are_deterministic_and_structural_order_is_input_independent(self):
        self.export("one")
        self.export("two")
        self.write_annotations(reversed(self.nodes))
        self.write_connections(list(reversed(self.rows)))
        self.export("reordered")
        for file in (self.root / "one").iterdir():
            self.assertEqual(file.read_bytes(), (self.root / "two" / file.name).read_bytes(), file.name)
            if file.suffix == ".csv":
                self.assertEqual(file.read_bytes(), (self.root / "reordered" / file.name).read_bytes(), file.name)

    def test_duplicate_and_overlapping_population_annotations_are_rejected(self):
        self.write_annotations(self.nodes + [self.nodes[0]])
        with self.assertRaisesRegex(ValueError, "duplicate annotation root ID"):
            self.export()
        self.write_annotations([*self.nodes, annotation(ROOT + 20, "MBON", cell_type="APL")])
        with self.assertRaisesRegex(ValueError, "overlapping population"):
            self.export()
        self.assertFalse((self.root / "output").exists())

    def test_malformed_connectivity_is_rejected_even_outside_the_selected_graph(self):
        for row, reason in [
            ((OTHER, PN, "CA_R", 0, *ACH), "nonpositive"),
            ((OTHER, PN, " ", 3, *ACH), "missing neuropil"),
            ((None, PN, "CA_R", 5, *ACH), "null"),
            ((OTHER, PN, "CA_R", 5, float("nan"), *ACH[1:]), "invalid gaba_avg"),
            ((OTHER, PN, "CA_R", 5, 1.1, *ACH[1:]), "invalid gaba_avg"),
        ]:
            with self.subTest(reason=reason):
                self.write_connections(self.rows + [row])
                with self.assertRaisesRegex(ValueError, reason):
                    self.export()
        self.assertFalse((self.root / "output").exists())

    def test_revision_and_checksum_mismatch_are_rejected(self):
        self.revision.write_text("0" * 40, encoding="ascii")
        with self.assertRaisesRegex(ValueError, "expected pinned annotation commit"):
            self.export()
        self.revision.write_text(extract.ANNOTATION_REVISION, encoding="ascii")
        with self.assertRaisesRegex(ValueError, "Git blob hash"):
            extract.export(self.root, self.root / "output")
        with patch.object(extract, "ANNOTATION_BLOB", extract.fingerprints(self.annotations, git_blob=True)["git_blob_sha1"]):
            with self.assertRaisesRegex(ValueError, "MD5 differs"):
                extract.export(self.root, self.root / "output")
        self.assertFalse((self.root / "output").exists())


if __name__ == "__main__":
    unittest.main()
