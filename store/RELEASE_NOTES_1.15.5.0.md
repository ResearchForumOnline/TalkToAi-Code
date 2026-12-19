# TalkToAi Code 9.6.5

## Run Muse Q from Models and setup

Open **Models → Recommended** and choose **Install Muse Q Q4_K_M** for the middle size. [SpectraMind Q - Muse Glimmer 1.5 30B](https://huggingface.co/shafire/SpectraMind-Q-Muse-Glimmer-1.5-30B-GGUF) is also available in Q3_K_M for lower memory use and Q5_K_M for higher weight precision. Each button installs a single standalone text GGUF and checks its length and SHA-256 at a pinned Hugging Face revision.

* Choose **Use an existing Muse Q** for your precision if you already have a direct or torrent download. The app verifies the bytes and can reuse the file on the same drive.
* A successful setup selects that model for **Local large**. Upgrading alone preserves your selected model. SpectraMind Q on Qwen4 remains available.
* Muse Q uses the Glimmer template and its four supported reasoning levels. An off request uses the lowest level. The model can run offline after setup. Internet features and hosted providers still require network access.
* Leave memory available for context, the desktop and runtime buffers. The file size alone does not indicate the total memory needed.

| Muse Q edition | File size | Best for |
|---|---:|---|
| Q4_K_M | 18.16 GB | First run and the highest exact score on our short test |
| Q3_K_M | 15.15 GB | Lower memory use |
| Q5_K_M | 20.77 GB | Higher weight precision |

[Read the comparison with SpectraMind Q on Qwen4](https://doi.org/10.5281/zenodo.25402902). The model weights download separately.
