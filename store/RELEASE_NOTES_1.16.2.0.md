# TalkToAi Code 9.7.2

## SpectraMind Q ZChip · Fit 3

Open **Models → Recommended** to install the new **Local large** model. Fit 3 is an optional 30.13 GB download. If you already have its IQ3_S GGUF, choose **Use an existing Fit 3 GGUF**. The installer checks the entire file before accepting it. The earlier SpectraMind Q file cannot satisfy the new check.

* In **Chat**, select **Local large** with Fit 3 and try `38 * 57`. The bundled ZMath calculator returns **2166** and labels the answer. It can handle supported whole-number expressions without starting the language model. Other questions continue through the usual chat route.
* On a fresh model launch the app checks the header, 40 trained attention matrices and output scales. It rechecks the scales when reusing the running model. A mismatch stops the request and tells you how to reinstall.
* Model comparison releases a temporary local server when it finishes and keeps a previously running session available.

The desktop update keeps your conversations, other models and route preferences. It never deletes older downloads automatically. No separate ZChip installation, cloud account or quantum hardware is needed for these local features.
