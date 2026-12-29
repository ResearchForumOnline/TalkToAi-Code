# How much time did the Fit 3 check save?

On one Windows x64 PC with an Intel Core i5-6400, the median time to check the selected ranges of an already installed SpectraMind Q ZChip Fit 3 model fell from **1.999 s to 0.971 s**. The new verifier finished sooner in eight of eight measured pairs. The paired runs used a warm filesystem cache on an SSD, and other desktop tasks were running. This measures only the pre-launch check. It says nothing about text generation speed, full-file verification at install time or performance in other applications.

Each run read the same 556,419,904 bytes in 42 regions of the 30,130,932,032-byte IQ3_S GGUF. Each region had to match its original SHA-256 value. Both readers verify the same file identity. ZMath chose the boundary before region 22. Python used two file positions and a pair of reusable 1 MiB buffers. The rule keeps a single reader for small or badly unbalanced inputs and single-CPU hosts. Reusing a running session checks only its output scales, just as before.

The first pair was a warm-up and is excluded. The first measured pair ran the old verifier first. The order alternated thereafter. Wall times include opening the file and waiting for both readers. The comparison uses unrounded medians.

| Pair | 9.9.5 seconds | 9.9.7 seconds |
| ---: | ---: | ---: |
| 1 | 1.997 | 0.960 |
| 2 | 1.970 | 0.973 |
| 3 | 2.001 | 0.969 |
| 4 | 2.048 | 0.963 |
| 5 | 1.988 | 0.983 |
| 6 | 2.216 | 1.091 |
| 7 | 2.258 | 1.562 |
| 8 | 1.997 | 0.947 |

## Try it locally

From the repository, run `python scripts/benchmark-fit3-verification.py "path/to/SpectraMind-Q-ZChip-Fit3-UD-IQ3_S.gguf"` with your existing model. This only reads the model. It does not start a server, modify a receipt or download weights. On a slower disk, seeking between regions may cost more than checking them sequentially.
