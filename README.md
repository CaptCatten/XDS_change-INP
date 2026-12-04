> [!IMPORTANT]
> **This repository is retired and kept only for reference.**
> The maintained version of the pipeline is now at
> **[CaptCatten/crystal_pipeline](https://github.com/CaptCatten/crystal_pipeline)**.
>
> - `crystal_pipeline.py` here is the last version before the move; it is identical to the first version in the new repository.
> - The other scripts (`XDS_aimless.py`, `XDS_to_dimple.py`, `dimple_run.py`, `dimple_check.py`, `aimless_readout.py`, `PanDDa_copy.py`, `clean_up_for_pandda.py`, `merge.py`, `calculate_missing_values.py`) are older single-step tools. `crystal_pipeline.py` replaces them.
> - `calculate_missing_values.py` (uniqueify + cad + phenix.maps) is no longer needed: DIMPLE already completes the reflection set, and its `final.mtz` contains filled 2mFo-DFc map coefficients (`FWT`/`PHWT`).

crystal_pipeline.py
This script processes every dataset under one visit in a single batch: XDS -> CCP4 (pointless, aimless, ctruncate, freerflag) -> DIMPLE (optional). It can then copy the good datasets into a folder ready for PanDDA.

All settings are in the USER CONFIGURATION section at the top of the script. Do not change anything below the line DO NOT CHANGE ANYTHING FROM THIS POINT ONWARDS.

Warning
Before running this script, make sure the raw-data tree and processed-data tree use the same relative folder layout (see Folder-layout rule). Do not move, rename, or delete files or folders under RAW_DATA_BASE_DIR or ROOT_DIR while the script is running, because recursive directory traversal can otherwise produce confusing partial results. If your raw and processed folder trees do not match, stop and talk to the script maintainer before using this script.

Requirements
Python 3.7 or newer
XDS, with xds_par on your PATH
CCP4 (tested with CCP4 9), including pointless, aimless, ctruncate, freerflag and dimple
Quick start
Open crystal_pipeline.py and set at least RAW_DATA_BASE_DIR, ROOT_DIR, CCP4_SETUP and MODE.

To run DIMPLE, set DIMPLE_PDB to a reference model in the same crystal form (space group and unit cell) as your data.

Run it:

python3 crystal_pipeline.py
To also keep a copy of the screen output, use python3 crystal_pipeline.py | tee pipeline.log.

Before it processes anything, the script checks that everything it writes will end up inside ROOT_DIR, and stops with an error if not (see Where the output goes).

Required paths
RAW_DATA_BASE_DIR
Set this to the absolute path containing the raw diffraction images (.cbf.gz) for the run or set of runs. Under this folder, you should have one subfolder tree per dataset or collection, and that tree must match the processed-data layout under ROOT_DIR. A typical example is:

/Data/Obelix_DataSafe2/BeamlineData/EMBL/20260425/RAW_DATA/CC464A/
Best practice is to keep a stable directory hierarchy, for example a protein directory before the puck directory, and then let the script iterate through all puck subfolders.

Example layouts:

RAW_DATA_BASE_DIR/
├── dataset1/*.cbf.gz
└── dataset2/*.cbf.gz
or

RAW_DATA_BASE_DIR/
└── Puck01/
    ├── Pin03/DS1/*.cbf.gz
    └── Pin04/DS2/*.cbf.gz
Only compressed .cbf.gz images are recognised; uncompressed .cbf files are ignored. Image numbers with 4, 5 or 6 digits all work.

ROOT_DIR
Set this to the absolute path containing the processed data you want the script to work on. The script searches recursively under this folder for XDS processing directories, defined as any folder containing XDS.INP. This means the script will find datasets no matter how many folder levels you use, such as visit, proposal, puck, pin, dataset, or xds_* subdirectories.

Example layouts:

ROOT_DIR/
├── dataset1/xds_run/XDS.INP
└── dataset2/xds_run/XDS.INP
or

ROOT_DIR/
└── Puck01/
    ├── Pin03/DS1/xds_run/XDS.INP
    └── Pin04/DS2/xds_run/XDS.INP
ROOT_DIR must exist and must not be inside RAW_DATA_BASE_DIR.

Folder-layout rule
This script depends on matching relative paths between ROOT_DIR and RAW_DATA_BASE_DIR. For each dataset, the folder above the XDS folder, relative to ROOT_DIR, must have the same relative path below RAW_DATA_BASE_DIR.

Example:

ROOT_DIR/Puck01/Pin03/DS1/xds_run/XDS.INP
RAW_DATA_BASE_DIR/Puck01/Pin03/DS1/*.cbf.gz
That relative path also becomes the dataset ID in the summary files, with / replaced by _ (here: Puck01_Pin03_DS1).

If your raw and processed folders do not follow the same subfolder layout, this script will not find the correct raw images automatically. If your layout does not look like this, stop and contact the script maintainer.

MODE
MODE	What it runs
"full"	rewrite XDS.INP -> XDS -> pointless/aimless/ctruncate/freerflag -> DIMPLE
"aimless-only"	pointless/aimless/ctruncate/freerflag -> DIMPLE (skips XDS)
"dimple-only"	DIMPLE only, on existing Final_with_FreeR.mtz files
"pandda-copy"	copies datasets that pass the PanDDA filter into PANDDA_RUN_DIR
DIMPLE only runs when DIMPLE_PDB is set (not None).
PANDDA_COPY_AFTER = True also runs the PanDDA copy at the end of "full", "aimless-only" or "dimple-only", in the same run. With False (the default), run the script again with MODE = "pandda-copy" when you want the copy. The copy needs DIMPLE output, so it is skipped (with a message) when DIMPLE_PDB is None.
In "aimless-only" mode, AIMLESS_INPUT_FILE decides where CCP4 starts: a .HKL file (e.g. XDS_ASCII.HKL) runs pointless + aimless; a .mtz file skips pointless and runs aimless directly.
Other settings
PREFIX_HINT (optional)
Only change this if you know your image filenames. If all images from a dataset start with a common prefix and there are other .cbf.gz files in the same folder, set PREFIX_HINT to that prefix.

Example:

TRIM72_00001.cbf.gz  ->  PREFIX_HINT = "TRIM72_"
If you are not sure, leave this as None.

XDS settings
In "full" mode the script rewrites XDS.INP for each dataset. It always starts from the untouched original, which it saves the first time as XDS_org.INP, so changes from earlier runs never pile up.

Setting	What it does
SPACE_GROUP_NUMBER, UNIT_CELL_CONSTANTS	Optional. Set both together, or XDS will stop with an error. Only added if XDS.INP does not already contain them; existing values are not replaced.
DATA_RANGE, SPOT_RANGE	Replace the matching line in XDS.INP. If XDS.INP has no such line, the setting is ignored (XDS then uses its default: spot range = data range).
DETECTOR_TYPE	"EIGER", "PILATUS" or None (keep what is in XDS.INP). "EIGER" also sets the matching pixel-value and overload limits.
CPU_CORES	Total CPU cores XDS may use. The script splits this into parallel jobs of at most 8 threads (8 -> 1 x 8, 12 -> 2 x 6, 16 -> 2 x 8), which is faster than one big job. None = all cores minus one. On a 20-core workstation, 16 was the fastest setting tested (~9.5 min per 3600-image dataset).
If XDS stops because too few spots could be indexed (INSUFFICIENT PERCENTAGE ... INDEXED REFLECTIONS), the script automatically retries with JOB= DEFPIX INTEGRATE CORRECT. This is normal and costs no extra time, because the retry continues from where XDS stopped. The XDS.INP used before the retry is kept as XDS_before_retry.INP.

CCP4 and DIMPLE settings
Setting	What it does
CCP4_SETUP	Path to ccp4.setup-sh. On the workstation: /usr/local/ccp4/ccp4-8.0/bin/ccp4.setup-sh.
DIMPLE_PDB	Reference model for DIMPLE, or None to skip DIMPLE. Use a model in the same crystal form as your data; a mismatched model gives a high Rfree.
DIMPLE_OUTDIR	Folder name for DIMPLE output, created inside each dataset's XDS folder. Must be a plain name like dimple_out, not a full path.
DIMPLE_EXTRA_ARGS	Extra DIMPLE options, e.g. "-s" (slower, more refinement cycles) or "-M0" (always run molecular replacement). "" = DIMPLE defaults.
PanDDA-copy settings
"pandda-copy" mode (or PANDDA_COPY_AFTER = True) copies Merged.mtz, final.mtz and final.pdb of every dataset that passes the filter into PANDDA_RUN_DIR/<dataset_id>/. The values are read from DIMPLE's final.pdb, so run DIMPLE first.

Setting	Keep datasets where	None means
PANDDA_SPACE_GROUP	space group matches exactly, e.g. "P 61"	any space group
PANDDA_RES_CUTOFF	resolution <= this value (Å)	any resolution
PANDDA_RFREE_CUTOFF	Rfree <= this value	any Rfree
Datasets that pass are also listed in PANDDA_FILTERED_FILE (default summary_filtered.txt).

Run settings
Setting	What it does
XDS_TIMEOUT_SECONDS, CCP4_TIMEOUT_SECONDS, DIMPLE_TIMEOUT_SECONDS	A program running longer than this is stopped and the dataset counts as failed. The CCP4 timeout applies to each CCP4 program separately.
LOG_SUBDIR	Name of the log folder inside each dataset's XDS folder (default logs).
DEBUG	True shows the programs' own output on screen instead of only in the log files.
Where the output goes
Everything is written inside ROOT_DIR; nothing is written into the raw-data folders. For each dataset, inside its XDS folder:

xds_run/
├── XDS.INP                 rewritten by the script ("full" mode)
├── XDS_org.INP             your original XDS.INP
├── XDS_ASCII.HKL, *.LP     XDS output
├── XDS_ASCII.mtz           pointless output
├── Merged.mtz              aimless output
├── Truncate.mtz            ctruncate output
├── Final_with_FreeR.mtz    freerflag output (input for DIMPLE)
├── dimple_out/             DIMPLE output (final.pdb, final.mtz, blob files)
└── logs/                   one log per program: XDS_run.log, aimless.log, dimple.log, ...
At the top of ROOT_DIR:

summary.txt: one line per dataset, ID;CRYSTAL;RES;Rfree (CRYST1 line, resolution and Rfree from DIMPLE's final.pdb; resolution falls back to aimless if DIMPLE did not run).
PanDDA_run/ and summary_filtered.txt: from "pandda-copy" mode or PANDDA_COPY_AFTER = True.
The script refuses to start if SUMMARY_FILE, PANDDA_RUN_DIR or PANDDA_FILTERED_FILE point outside ROOT_DIR.

What you see while it runs
A progress bar over all datasets, and one line per program with its start time and duration. In a terminal the running program shows a live timer.
If a program fails, the script says which one and which log file to check, then moves on to the next dataset.
If anything else goes wrong with a dataset (e.g. a full disk or a permission problem), the script prints UNEXPECTED ERROR, writes the details to logs/pipeline_error.log in that dataset's XDS folder, and also moves on. One bad dataset never stops the batch; only Ctrl-C does.
At the end, a count of successes and failures for XDS, CCP4 and DIMPLE, plus how many datasets DIMPLE found unmodelled blobs in (potential ligand density), and a list of every dataset that failed or was skipped, with the reason.
Processing order
Datasets are processed in alphabetical order of their folder paths, so summary.txt lists them in that order too.

Practical notes
Use absolute paths.
Avoid spaces or hyphens in newly created file or folder names; underscores are safer.
Do not reorganize the copied beamline directory tree unless you also preserve the raw/processed path mapping exactly.
Running the script again on the same ROOT_DIR overwrites the previous results for each dataset it processes.
This is a lab utility script with strict assumptions; if those assumptions are violated, failures are expected rather than surprising.
