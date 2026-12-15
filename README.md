# OpenImageQC

Review a batch of images before delivery. Find undersized files, duplicates and unusual exposure, inspect each image at full size and export your decisions.

[Руководство на русском](README_RU.md) · [Contributing](CONTRIBUTING.md)

![Offline review of six built-in reference images](docs/demo.png)

## Start in a browser

[Download OpenImageQC.html · v3.0.0-beta.7 · 15.6 MB](https://github.com/matekate1995/OpenImageQC/releases/download/v3.0.0-beta.7/OpenImageQC.html) and open the saved file in a current desktop browser. If you have the ZIP, extract it first. No server, API key, installation or internet connection is needed for this mode. The interface supports English and Russian.

1. Explore the six reference images. With the default settings, three pass and three need review. Terracotta falls below 4 MP, Mist has low contrast, and Dunes_copy is identical to Dunes.
2. Select **Add images** or **Open folder**. Your first import replaces the demo. Later imports append to the current batch. Drag individual files onto the page as an alternative. Folder selection depends on browser support.
3. Filter the queue. Use the arrow keys to navigate, click a preview for full screen and click again for native size. Use **1** to keep, **2** to review and **3** to reject. The decision menu can restore the automatic result.
4. Save **CSV** or **JSON** before closing the page. Both exports include the entire batch, original automatic assessments, manual decisions and matching filenames. Clearing or reloading discards the session.

The browser page reads selected files and never moves or uploads originals. It blocks network connections through its content security policy. File names and relative paths can appear in exported reports. CSV prefixes formula-like text with an apostrophe. JSON preserves the original strings.

## Pick a pair

Add two to four variations and select **Pick a pair**. For several sets in one import, name each series with a common stem and suffixes such as `winter_0.jpg` through `winter_3.jpg`.

**Prefer brighter shots** is on by default. It compares midtones within each series and reduces the advantage of frames with blown highlights. When the face area can be measured in all candidates, it also contributes to the comparison. Both preferences are available above the image list and in **Pick a pair**. Turn both off for Beta 5 scoring. Your manual choices stay in place. The preference only affects selection and never edits the photos.

**Portrait** is on by default. When at least two suitable frames in a series have a clearly visible main face, softer lighting on the cheeks and chin can adjust the ranking by up to 6 points in either direction. Mouth opening and lip position can contribute up to 2 points either way. These estimates can miss subtle expressions. Check your shortlist manually. Turn off **Portrait** to use Beta 6 scoring.

The first recommendation uses brightness, exposure, contrast and quiet areas, with a 12-point deduction below the resolution threshold. **Prefer opposite sides** gives priority to a suitable second frame with the subject on the other side, then to a different facing direction. The app can recommend just one frame if the rest are duplicates or unsuitable.

Check each card for its reason and open **Score details** to compare the components. Embedded models estimate framing and pose locally. Direction estimates can be unreliable with profiles, small faces or hidden eyes. You can correct the estimates and change the shortlist manually. Use **Download ZIP** above the image list or in **Pick a pair** to save selected originals from all sets. ZIP stores the original file bytes without recompression or resizing. Keep each export under 2 GB. CSV and JSON reports include the selection explanations and the brightness and portrait adjustments.

## How to interpret results

| Check | Method | Caveat |
| --- | --- | --- |
| Resolution | Width × height, with a configurable threshold | 4 MP is an editable default |
| Exact duplicate | SHA-256 of the file when Web Crypto is available | Metadata changes the digest |
| Similar image | 64-bit luminance difference hash with up to three bit differences and similar aspect ratios | A review hint that can miss crops or flag distinct compositions |
| Tonal range | Luminance spread and extreme pixels on a 96 × 96 sample composited on gray | Intentional graphics, night scenes and transparent files may trigger warnings |
| Readability | Browser decoding of JPEG, PNG, WebP, BMP and AVIF | Codec support depends on the browser |

The first file in a duplicate pair remains the reference. Similarity is checked against earlier images in this session. Comparisons grow quadratically with batch size. Large individual files also require memory for decoding. A pass only covers the active checks. It does not certify sharpness, anatomy, rights or marketplace acceptance.

## Optional Python review with OpenAI

This separate Russian-language Tkinter app can request an assessment of visible issues such as malformed hands or text, then inspect selected crops. The browser does not call this app. There is no automatic transfer of reports between modes.

Use Python 3.12 with Tkinter. Run `start_windows.bat` or `start_mac.command` in the extracted folder. The launchers install dependencies into a local virtual environment. For a manual start on macOS, use the commands below.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python stock_qc.py
```

On Windows use `py -3.12 -m venv .venv` and replace `.venv/bin/python` with `.venv\Scripts\python.exe`. The app accepts an API key in its masked field or through the OPENAI_API_KEY environment variable. Optional MediaPipe assistance requires the additional dependencies in requirements-hands.txt.

- Start with a small test folder. The app sends JPEG previews and, when selected, image crops to the OpenAI API. Only process images you are authorized to send. API requests can incur charges. The built-in budget uses estimated token rates and can overshoot. Check your account and model availability before a large run.
- In the default report-only mode, originals stay in place. The Python app writes results.csv, results.json and cache.json under QC_results in the chosen folder. Repeated checks may reuse cached assessments. Use a fresh folder for a new independent run.
- Optional moving sorts originals into GOOD, REVIEW or BAD after confirmation. Back up files first. Errors leave the source in place. The names GOOD, REVIEW, BAD, ERROR and QC_results are reserved at the input root.
- A model can miss defects or flag valid details. Inspect the results yourself before taking action. Automated tests use simulated responses and do not measure model accuracy.

## Development checks

With an activated virtual environment, run the following from the project root.

```sh
python -m pip install -r requirements.txt playwright
python -m playwright install chromium --only-shell
python -m unittest discover -s tests -v
python tests/browser_smoke.py
```

Tests use generated files and mocked API calls. The browser smoke test covers both languages, filtering, preview, manual overrides, corrupt input, export and absence of outgoing HTTP requests. See [Contributing](CONTRIBUTING.md) to report an issue or propose a change.

