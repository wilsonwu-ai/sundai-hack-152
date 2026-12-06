"""scripts/john_check.py on small synthetic files (made-up genes, positions and alleles; no patient data)."""
import gzip
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("john_check", ROOT / "scripts" / "john_check.py")
jc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(jc)

HEADER = "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tsample\n"
MODULE = 32_734  # distance between the two module copies in this toy layout

GENES = {
    "GENEA": {"chrom": "chr9", "start": 1000, "end": 5000, "strand": -1, "transcript": "ENST00000000001",
              "exons": [[1, 4000, 5000], [2, 2500, 3000], [3, 1000, 1500]], "cds": [1200, 4500]},
    "C4A": {"chrom": "chr6", "start": 10000, "end": 20000, "strand": 1, "exons": [[1, 10000, 20000]]},
    "CYP21A1P": {"chrom": "chr6", "start": 20500, "end": 23000, "strand": 1, "exons": [[1, 20500, 23000]]},
    "TNXA": {"chrom": "chr6", "start": 23500, "end": 27000, "strand": -1, "exons": [[1, 23500, 27000]]},
    "C4B": {"chrom": "chr6", "start": 10000 + MODULE, "end": 20000 + MODULE, "strand": 1,
            "exons": [[1, 10000 + MODULE, 20000 + MODULE]]},
    "CYP21A2": {"chrom": "chr6", "start": 53234, "end": 55734, "strand": 1, "exons": [[1, 53234, 55734]]},
    "TNXB": {"chrom": "chr6", "start": 56234, "end": 90000, "strand": -1, "transcript": "ENST00000000015",
             "exons": [[1, 89000, 90000], [2, 70000, 71000], [3, 56234, 58000]], "cds": [56500, 89500]},
}


def _vcf(path, rows, meta=("##fileformat=VCFv4.2",)):
    with gzip.open(path, "wt") as fh:
        fh.write("\n".join(meta) + "\n" + HEADER)
        for r in rows:
            fh.write("\t".join(map(str, r)) + "\n")


def _csq(pos, ref, alt, bcsq, gt, mask, filt="."):
    return ["chr9", pos, ".", ref, alt, 30, filt, f"BCSQ={bcsq}", "GT:AD:BCSQ", f"{gt}:1,1:{mask}"]


def _fixture(tmp_path):
    ann = tmp_path / "genes.json"
    ann.write_text(json.dumps({"source": "test annotation", "genes": GENES}))
    tx = "ENST00000000001"
    _vcf(tmp_path / "calls.vcf.gz", [
        _csq(1250, "T", "C", f"missense|GENEA|ENST00000000009|protein_coding|-|7R>7W|1250T>C,"
                             f"missense|GENEA|{tx}|protein_coding|-|5R>5W|1250T>C", "0|1", 2),
        _csq(1300, "C", "T", f"stop_gained|GENEA|{tx}|protein_coding|-|100W>100*|1300C>T", "1|0", 1),
        _csq(1400, "CTT", "C", "intron|GENEA||protein_coding", "1|0", 1),
        _csq(2700, "G", "GA", f"frameshift|GENEA|{tx}|protein_coding|-|50|2700G>GA", "0|1", 2),
        _csq(2900, "C", "A", f"missense|GENEA|{tx}|protein_coding|-|60A>60S|2900C>A", "1|0", 1),
        _csq(4200, "A", "G", f"missense|GENEA|{tx}|protein_coding|-|10D>10G|4200A>G", "1|1", 3),
    ])
    (tmp_path / "confident.bed").write_text("chr9\t999\t2850\nchr9\t2950\t6000\nchr6\t5000\t95000\n")
    cv = "criteria_provided,_single_submitter"
    _vcf(tmp_path / "clinvar.vcf.gz", [
        [9, 1401, "111", "TTT", "T", ".", ".", f"CLNSIG=Pathogenic;CLNREVSTAT={cv};CLNDN=Test_disease_A"],
        [9, 2000, "333", "G", "T", ".", ".", f"CLNSIG=Likely_pathogenic;CLNREVSTAT={cv};CLNDN=Test_disease_A"],
        [9, 2920, "444", "C", "G", ".", ".", f"CLNSIG=Pathogenic;CLNREVSTAT={cv};CLNDN=Test_disease_B"],
        [9, 4200, "222", "A", "G", ".", ".",
         "CLNSIG=Benign;CLNREVSTAT=criteria_provided,_multiple_submitters,_no_conflicts;CLNDN=not_provided"],
    ], meta=("##fileformat=VCFv4.1", "##fileDate=2026-11-29"))
    # a TNXA-to-TNXB module deletion on copy 2
    _vcf(tmp_path / "sv.vcf.gz", [["chr6", 25000, ".", "A" * (MODULE + 1), "A", 30, "PASS", ".", "GT:AD", "0|1:0,1"]])
    _vcf(tmp_path / "reads.vcf.gz", [["chr9", 2600, "s1", "N", "<DEL>", 60, "PASS",
                                      "SVTYPE=DEL;SVLEN=-200;END=2800;SUPPORT=12;AF=0.5", "GT:DR:DV", "0/1:10:12"]])
    return ["--csq", str(tmp_path / "calls.vcf.gz"), "--bed", str(tmp_path / "confident.bed"),
            "--sv-assembly", str(tmp_path / "sv.vcf.gz"), "--sv-reads", f"hifi={tmp_path / 'reads.vcf.gz'}",
            "--clinvar", str(tmp_path / "clinvar.vcf.gz"), "--annotation", str(ann),
            "--genes", "GENEA,TNXB", "--flank", "500"]


def test_bitmask_interleaves_copies_and_falls_back_to_genotype():
    e = {"dna": "1250T>C"}
    assert jc.entry_copies(0, e, 1, [1, 0], ["C"]) == ([1], "bitmask")
    assert jc.entry_copies(0, e, 2, [0, 1], ["C"]) == ([2], "bitmask")
    assert jc.entry_copies(0, e, 3, [1, 1], ["C"]) == ([1, 2], "bitmask")
    assert jc.entry_copies(1, e, 2, [0, 1], ["C"]) == ([2], "genotype")  # entry 1 has no bit in the mask
    # multi-allelic: the entry describes ALT 2, which only copy 1 carries
    assert jc.entry_copies(3, {"dna": "10A>T"}, 0, [2, 1], ["G", "T"]) == ([1], "genotype")


def test_shifted_indels_match_only_when_the_same_sequence_is_nearby():
    assert jc.same_shifted_indel(("del", 1400, "TT"), ("del", 1401, "TT"))
    assert jc.same_shifted_indel(("del", 100, "AC"), ("del", 101, "CA"))
    assert not jc.same_shifted_indel(("del", 100, "AC"), ("del", 300, "AC"))
    assert not jc.same_shifted_indel(("del", 100, "AC"), ("ins", 100, "AC"))
    assert not jc.same_shifted_indel(("del", 100, "AC"), ("del", 100, "AG"))
    assert jc.indel_signature(1400, "CTT", "C") == ("del", 1400, "TT")
    assert jc.indel_signature(10, "ACGT", "AGGT") is None


def test_end_to_end(tmp_path):
    args = _fixture(tmp_path)
    out = tmp_path / "check-1"
    assert jc.main(args + ["--out", str(out)]) == 0
    res = json.loads((out / "results.json").read_text())
    gene = {g["gene"]: g for g in res["genes"]}
    a = gene["GENEA"]
    assert a["verdict"] == "Both copies carry a damaging change."
    assert (a["coverage"]["covered"], a["coverage"]["bases"]) == (1203, 1303)
    calls = {c["pos"]: c for c in a["calls"]}
    assert calls[1300]["copies"] == [1] and calls[1300]["class"] == "damaging"
    assert calls[1300]["protein"] == "p.W100*"
    assert calls[2700]["copies"] == [2] and calls[2700]["class"] == "damaging"
    assert calls[1400]["class"] == "damaging"
    assert calls[1400]["clinvar"]["match"] == "same indel at a shifted position"
    assert calls[1250]["copies"] == [2] and calls[1250]["class"] == "uncertain"
    assert calls[1250]["canonical"] and "genotype" in calls[1250]["assigned_by"]
    assert calls[2900]["confident"] is False and calls[2900]["class"] == "uncertain"
    assert 4200 not in calls  # ClinVar benign calls are counted, not tabled
    benign = {c["pos"]: c for c in a["benign_calls"]}
    assert benign[4200]["class"] == "benign" and benign[4200]["clinvar"]["stars"] == 2
    assert calls[1400]["canonical"] is None  # an intron consequence names no transcript
    assert a["clinvar_plp"]["records"] == 3 and a["clinvar_plp"]["carried"] == ["111"]
    assert a["clinvar_plp"]["reference_in_confident_regions"] == 1
    assert a["clinvar_plp"]["outside_confident_regions"] == 1
    reads = [s for s in a["svs"] if s["source"] == "hifi"]
    assert len(reads) == 1 and reads[0]["copies"] == [] and reads[0]["coding_exons"] == [2]
    t = gene["TNXB"]
    assert t["damaging"]["2"] and not t["damaging"]["1"]
    assert t["verdict"].startswith("One copy carries a damaging change")
    events = res["rccx"]["events"]
    assert len(events) == 1 and events[0]["meaning"].startswith("TNXA/TNXB fusion")
    assert res["meta"]["clinvar_date"] == "2026-11-29"
    report = (out / "report.md").read_text()
    assert "Private." in report and "\u2014" not in report
    with pytest.raises(SystemExit):
        jc.main(args + ["--out", str(out)])
