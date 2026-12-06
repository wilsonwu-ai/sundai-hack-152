# Method

## The question

One tumor, two numbers. A bulk-RNA deconvolution puts one immune cell type at a sizeable fraction of cells. Single-cell RNA from the same tumor finds that type at a fraction many times smaller. MixCheck asks which is right, using only the tumor's own data.

## A fraction of cells, not of RNA

Cell types carry different amounts of RNA. Immune cells hold roughly a third of what a tumor cell holds. A bulk sample mixes RNA, so a fit returns mRNA fractions m_k, not cell fractions. For type k with N_k cells and content c_k (mean total count per cell):

- single-cell mRNA fraction: m_k = N_k c_k / sum_j N_j c_j
- cell fraction from a fit: n_k = (m_k / c_k) / sum_j (m_j / c_j)

A tool that reports m_k as "percent of cells" overstates small, RNA-poor types and understates large, RNA-rich ones. Everything here is converted to cells at the end.

## The tumor's own reference

The reference profile of type k is p_k(g) = sum of counts of gene g over cells of type k, divided by that type's total over the shared genes G. Each profile sums to 1. Building it from this tumor's single-cell data avoids borrowing a generic atlas: a gene sold as a marker of one cell type may mostly come from another in this tumor. Types with fewer than 20 cells merge into "Other", except the target and the spike type, which are never merged; N_k is always reported, because a profile from 180 cells is thin.

The model on any gene subset is b(g) = sum_k m_k p_k(g), where b is the bulk scaled to sum to 1 over G. Columns of the reference are never renormalised after choosing a subset. The raw coefficient sum is reported as a diagnostic, then m is normalised to 1.

## The fit

Genes are the top 50 markers per type (specificity s_k(g) = log2((p_k + 1e-7) / (max over j != k of p_j + 1e-7)) of at least 1). The fit is weighted non-negative least squares with weights 1 / mean_k S_gk, then Huber IRLS (scale = 1.4826 x median absolute weighted residual, Huber constant 1.345) to resist single wild genes.

## Trimming is relative to the fit, not to the single-cell pseudo-bulk

Bulk TPM and probe-based single-cell data disagree gene by gene, so some genes must be trimmed. The tempting rule keeps genes where the bulk matches the single-cell pseudo-bulk q(g) = sum_k m_k p_k(g). That is circular. If the bulk really holds more of a cell type than the single-cell sample does, the genes that carry that signal are exactly the ones where bulk and q disagree. Dropping them pulls the answer toward the single-cell answer before the fit has spoken.

MixCheck trims against the fitted model instead:

1. fit Huber IRLS on the gene set;
2. compute e_g = S_g m and d_g = log2((b_g + 1e-9) / (e_g + 1e-9));
3. keep genes with |d_g - median(d)| <= tau (default tau = 3, so only genes more than about 8-fold off the fit go);
4. refit on the kept genes and repeat until the kept set stops changing (at most 10 rounds). A kept set that cycles is settled on the genes every set in the cycle keeps.

A gene survives if it agrees with the model that the data itself selected. The q-based log ratio is reported as a diagnostic only. Test 5 in the suite (synthetic data) puts 7.7% of one type in the bulk but only 0.3% in the reference cells, and requires the estimate to land within 1.5 percentage points of 7.7%, at the default and at tau = 1.

## Why the default threshold is loose

Trimming against the fit has a failure of its own. When the fit overestimates a rare type, that type's marker genes sit below the fit, and a strict threshold removes them as outliers. Those genes are the evidence against the overestimate, so the estimate confirms itself.

`scripts/power_check.py` measures this on synthetic data. It builds 16 worlds. In each, the single-cell reference holds the rare type at 0.3% (60 of 20,000 cells), 30% of its markers are also made by the tumor type (at a quarter of the marker level), and the bulk holds the rare type at 0.3% or 7.7%. Gene-level platform factors have a log-scale SD of 0.4 (a typical gene off by 1.5-fold) or 0.8 (2.2-fold). One condition adds 5% of genes at 100-fold off. Each run uses 60 bootstrap draws.

| Trimming | Platform noise | True 0.3%: median (max) | True 7.7%: median (range) | 95% CI excludes the other value |
| --- | --- | --- | --- | --- |
| tau = 1 | SD 0.4 | 0.71% (7.89%) | 8.35% (5.98 to 11.13%) | 88% of runs at 0.3%, 100% at 7.7% |
| tau = 1 | SD 0.8 | 1.72% (9.16%) | 10.72% (4.72 to 17.38%) | 75%, 100% |
| tau = 3 (default) | SD 0.4 | 0.65% (1.96%) | 8.28% (6.53 to 10.56%) | 100%, 100% |
| tau = 3 (default) | SD 0.8 | 1.47% (4.86%) | 9.39% (6.32 to 14.31%) | 100%, 100% |
| tau = 3 (default) | SD 0.4, 5% of genes 100x off | 0.59% (1.64%) | 8.22% (6.70 to 10.15%) | 100%, 100% |
| none | SD 0.4, 5% of genes 100x off | 0.57% (2.22%) | 8.47% (6.23 to 9.89%) | 100%, 100% |

At SD 0.4, the worst tau = 1 world turned a true 0.3% into 7.89% after trimming removed 26 of the type's 50 markers; at SD 0.8, one gave 9.16% after removing 30 of 47. In the first world the default kept all 50 markers and gave 0.51% (`tests/test_stability.py` pins this case). At tau = 3, nominal 95% intervals held the truth in 81 to 94% of runs, because they resample genes only. Read them as roughly 90% intervals.

The summary reports two stability checks for the target: its estimate across tau in {1, 2, 3, none}, and how many of its own marker genes the default fit kept. If fewer than four in five survive, the summary warns that the estimate may be self-confirming.

Reported alongside the default: weighted NNLS on markers without trimming, the trimmed fit on all informative genes, and the default across tau in {1, 2, 3, infinity}. Confidence intervals resample the final gene set with replacement (500 draws, seeded) with the kept set held fixed.

## Two direct checks

These do not depend on the deconvolution fit.

**Marker provenance.** For a gene g, share_k(g) = m_k p_k(g) / q(g), using the single-cell composition. The shares sum to 1 and show which cells make this gene's transcripts in this tumor. A classic immune marker that is also expressed by tumor cells will show most of its transcripts coming from the tumor.

**Expected versus observed signal.** For a claimed cell fraction f of type k*, set n_k* = f, scale the other types' single-cell cell fractions to fill 1 - f, convert to mRNA fractions with c_k, and compute the expected profile e(g) = sum_k m_k p_k(g). At the top markers of k*, report observed (b) over expected (e) per gene and the median. The same is done for the deconvolution estimate and for the single-cell composition. A median far below 1 under the claim means the bulk holds much less k*-specific RNA than the claim needs.

## Caveats

- Single-cell data from a probe-based FFPE assay and bulk TPM are different platforms. Trimming and the Huber loss reduce, not remove, gene-level bias.
- Small populations give noisy profiles and wide intervals. The bootstrap resamples genes only, so it does not include reference sampling noise.
- The single-cell block is not recorded. Real differences between tissue blocks are possible, and the two bulk profiles come from different blocks. A disagreement can be biology as well as method.
- Validation so far is on synthetic data. The self-check (spike a type into pseudo-bulks built from held-out cells) is meant to run on the real single-cell data before the result is trusted.
- The bulk values must be linear (TPM, FPKM or counts). Log values squash the range and inflate rare types, so the loader never picks a column named as log values and refuses a column whose values look log-scaled. Spreadsheet exports (padded numbers, thousands separators, "-" for zero) are read, and the load report gives the column total: TPM should sum to about one million. Check the reported value column before reading a result.
