from __future__ import annotations

import os
import re
import signal
import shutil
import subprocess
import sys
import threading
import time
import traceback
from datetime import datetime
from dataclasses import dataclass

# ============================================================
# USER CONFIGURATION
# If you do not want to change a parameter, leave as None.
# Paths should be absolute.
# When naming files or folder please do not use space or hyphens
# Underscore is the safest option as always
# DO NOT MOVE ANY FILES OR FOLDER THAT THIS SCRIPT IS WORKING ON
# WHILE EVERYTHING IT IS RUNNING
# ============================================================

# Path of your raw data root directory, grouped by dataset id
RAW_DATA_BASE_DIR = "/path/to/raw_data/CC138A/"

# Path of your processed data set (contains XDS.INP, XDS_ASCII.HKL, etc.)
ROOT_DIR = "/path/to/process/data/"

# If your dataset has a common prefix, or you have a unique identifier
# you want to restrict to, set it here (e.g. "TRIM72_"). Otherwise leave as None.
PREFIX_HINT = None

# Optional space group / cell (if known)
# If you change this, also change the unit cell constants,
# or XDS will produce an error.
SPACE_GROUP_NUMBER = None
UNIT_CELL_CONSTANTS = None

DATA_RANGE = "1 3600"
SPOT_RANGE = "1 3600"
DETECTOR_TYPE = "EIGER"   # "EIGER", "PILATUS", or None

# Total number of CPU cores XDS may use (e.g. 12).
# XDS works fastest as several parallel jobs of a few threads each, so the
# script splits this up for you (12 -> 2 jobs x 6 threads, 16 -> 2 x 8).
# None = all cores of this computer minus one.
CPU_CORES = 16

# Path to CCP4 setup script for pointless/aimless/ctruncate/freerflag
# if you are using the work station copy the path below
# "/usr/local/ccp4/ccp4-8.0/bin/ccp4.setup-sh"
CCP4_SETUP = "/opt/xtal/ccp4-9/bin/ccp4.setup-sh"

DIMPLE_PDB = "/home/lauren/Desktop/TRIM72_input/TRIM72_for_DIMPLE.pdb"   # None to skip DIMPLE
DIMPLE_OUTDIR = "dimple_out"
# Extra DIMPLE options, e.g. "-s" (slow: more refinement cycles) or
# "-M0" (always run molecular replacement). "" = DIMPLE defaults.
DIMPLE_EXTRA_ARGS = ""

# Pipeline mode - what each mode runs:
#   "full"          XDS -> pointless/aimless/ctruncate/freerflag -> DIMPLE
#   "aimless-only"  pointless/aimless/ctruncate/freerflag -> DIMPLE
#                   (skips XDS; starts from AIMLESS_INPUT_FILE, see below)
#   "dimple-only"   DIMPLE only (needs Final_with_FreeR.mtz from an earlier run)
#   "pandda-copy"   copies datasets that pass the PanDDA filter into PANDDA_RUN_DIR
# DIMPLE only runs when DIMPLE_PDB is set (not None).
MODE = "full"

# Also run the PanDDA copy at the end of "full", "aimless-only" or
# "dimple-only" mode? True = yes, False = no (then run the script again
# with MODE = "pandda-copy" when you want it). Uses the filter settings
# in the PanDDA copy section below.
PANDDA_COPY_AFTER = False

# Timeouts
XDS_TIMEOUT_SECONDS = 3600
CCP4_TIMEOUT_SECONDS = 1800
DIMPLE_TIMEOUT_SECONDS = 3600

# Summary file
SUMMARY_FILE = os.path.join(ROOT_DIR, "summary.txt")

# In aimless-only mode: which file triggers CCP4?
#   - If this is *.HKL  → start from HKL, run pointless + aimless.
#   - If this is *.mtz  → start from MTZ, run aimless only.
AIMLESS_INPUT_FILE = "XDS_ASCII.HKL"

# Name of the subfolder (inside each processing folder) where log files go
LOG_SUBDIR = "logs"

# Debug flag: show subprocess output if True
DEBUG = False

# ---------------- PanDDA copy (MODE = "pandda-copy" or PANDDA_COPY_AFTER = True) ----------------
# Collects Merged.mtz, final.mtz and final.pdb of every dataset that
# passes the filter below into PANDDA_RUN_DIR/<dataset_id>/.
# Needs DIMPLE output, so it only makes sense after DIMPLE has run.
PANDDA_RUN_DIR = os.path.join(ROOT_DIR, "PanDDA_run")

# Filter. Set any of these to None to skip that check.
PANDDA_SPACE_GROUP = "P 61"      # must match the space group in final.pdb exactly; None = any space group
PANDDA_RES_CUTOFF = 3.0          # keep datasets with resolution <= this (Å)
PANDDA_RFREE_CUTOFF = 0.6        # keep datasets with Rfree <= this

# List of datasets that passed the filter (same format as summary.txt)
PANDDA_FILTERED_FILE = os.path.join(ROOT_DIR, "summary_filtered.txt")

# ============================================================
# ===== DO NOT CHANGE ANYTHING FROM THIS POINT ONWARDS =======
# ============================================================

# if you do and things break, I might not know how to fix it..

# ============================================================
# ENVIRONMENT
# ============================================================

@dataclass
class PipelineEnv:
    raw_data_base_dir: str
    root_dir: str
    prefix_hint: str | None
    space_group_number: int | None
    unit_cell_constants: str | None
    data_range: str | None
    spot_range: str | None
    detector_type: str | None
    ccp4_setup: str
    dimple_pdb: str | None
    dimple_outdir: str
    dimple_extra_args: str
    xds_timeout: int
    ccp4_timeout: int
    dimple_timeout: int
    summary_file: str
    aimless_input_file: str
    log_subdir: str = "logs"
    pandda_run_dir: str = ""
    pandda_space_group: str | None = None
    pandda_res_cutoff: float | None = None
    pandda_rfree_cutoff: float | None = None
    pandda_filtered_file: str = ""
    pandda_copy_after: bool = False
    cpu_cores: int | None = None
    debug: bool = False


ENV = PipelineEnv(
    raw_data_base_dir=RAW_DATA_BASE_DIR,
    root_dir=ROOT_DIR,
    prefix_hint=PREFIX_HINT,
    space_group_number=SPACE_GROUP_NUMBER,
    unit_cell_constants=UNIT_CELL_CONSTANTS,
    data_range=DATA_RANGE,
    spot_range=SPOT_RANGE,
    detector_type=DETECTOR_TYPE,
    ccp4_setup=CCP4_SETUP,
    dimple_pdb=DIMPLE_PDB,
    dimple_outdir=DIMPLE_OUTDIR,
    dimple_extra_args=DIMPLE_EXTRA_ARGS,
    xds_timeout=XDS_TIMEOUT_SECONDS,
    ccp4_timeout=CCP4_TIMEOUT_SECONDS,
    dimple_timeout=DIMPLE_TIMEOUT_SECONDS,
    summary_file=SUMMARY_FILE,
    aimless_input_file=AIMLESS_INPUT_FILE,
    log_subdir=LOG_SUBDIR,
    pandda_run_dir=PANDDA_RUN_DIR,
    pandda_space_group=PANDDA_SPACE_GROUP,
    pandda_res_cutoff=PANDDA_RES_CUTOFF,
    pandda_rfree_cutoff=PANDDA_RFREE_CUTOFF,
    pandda_filtered_file=PANDDA_FILTERED_FILE,
    pandda_copy_after=PANDDA_COPY_AFTER,
    cpu_cores=CPU_CORES,
    debug=DEBUG,
)


# ============================================================
# UTILS
# ============================================================

def run_cmd(cmd, cwd, timeout, env: PipelineEnv):
    """Run a command. Returns (ok, returncode, timed_out).
    On timeout the whole process group is killed, so programs started
    through bash (xds_par, aimless, dimple, ...) do not keep running."""
    out = None if env.debug else subprocess.DEVNULL
    try:
        p = subprocess.Popen(cmd, cwd=cwd, stdout=out, stderr=out,
                             text=True, start_new_session=True)
    except Exception:
        return False, 125, False
    try:
        rc = p.wait(timeout=timeout)
        return rc == 0, rc, False
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except Exception:
            p.kill()
        p.wait()
        return False, 124, True


def resolve_cpu_cores(cpu_cores):
    """CPU_CORES setting -> number of cores. None = all cores minus one."""
    if cpu_cores is None:
        return max(1, (os.cpu_count() or 2) - 1)
    n = int(cpu_cores)
    if n < 1:
        raise ValueError(f"CPU_CORES must be 1 or more (or None), got {cpu_cores}")
    return n


def split_cpu_cores(total, max_threads_per_job=8):
    """Total cores -> (jobs, threads per job), never using more than total.
    One XDS job does not use many threads efficiently, so use several
    smaller jobs: 8 -> 1x8, 12 -> 2x6, 16 -> 2x8, 19 -> 3x6."""
    jobs = -(-total // max_threads_per_job)   # round up
    return jobs, total // jobs


def _inside(path, folder):
    path, folder = os.path.realpath(path), os.path.realpath(folder)
    return os.path.commonpath([path, folder]) == folder


def check_output_locations(env: PipelineEnv):
    """Make sure everything the pipeline writes ends up inside ROOT_DIR
    (the processed data folder). Returns a list of problems; empty = OK."""
    problems = []
    if not os.path.isdir(env.root_dir):
        problems.append(f"ROOT_DIR does not exist: {env.root_dir}")
        return problems
    if env.raw_data_base_dir and os.path.isdir(env.raw_data_base_dir) \
            and _inside(env.root_dir, env.raw_data_base_dir):
        problems.append("ROOT_DIR must not be inside RAW_DATA_BASE_DIR "
                        "(output would end up next to the raw images)")
    outdir = env.dimple_outdir
    if os.path.isabs(outdir) or ".." in os.path.normpath(outdir).split(os.sep):
        problems.append(f"DIMPLE_OUTDIR must be a plain folder name like 'dimple_out' "
                        f"(it is created inside each dataset folder), got '{outdir}'")
    for name, path in (("SUMMARY_FILE", env.summary_file),
                       ("PANDDA_RUN_DIR", env.pandda_run_dir),
                       ("PANDDA_FILTERED_FILE", env.pandda_filtered_file)):
        if path and not _inside(path, env.root_dir):
            problems.append(f"{name} must be inside ROOT_DIR ({env.root_dir}), got '{path}'")
    return problems


def walk_sorted(root, skip_dirs=()):
    """os.walk in alphabetical order, never entering skip_dirs."""
    skip = {os.path.abspath(d) for d in skip_dirs if d}
    for subdir, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs
                         if os.path.abspath(os.path.join(subdir, d)) not in skip)
        yield subdir, dirs, sorted(files)


def log_file(folder, name, env: PipelineEnv):
    """Path of a log file inside the dataset's log subfolder (created if needed)."""
    log_dir = os.path.join(folder, env.log_subdir)
    os.makedirs(log_dir, exist_ok=True)
    return os.path.join(log_dir, name)


def find_log(folder, name, env: PipelineEnv):
    """Find an existing log: log subfolder first, then the old location (older runs)."""
    new = os.path.join(folder, env.log_subdir, name)
    return new if os.path.isfile(new) else os.path.join(folder, name)


def _fmt_duration(seconds):
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h {m:02d}m {s:02d}s"
    if m:
        return f"{m}m {s:02d}s"
    return f"{s}s"


def _live_output():
    """True when printing to a real terminal (not piped into tee or a file)."""
    return sys.stdout.isatty()


def progress_bar(done, total, label="", width=30):
    """Overall progress over datasets, e.g. [##########----------]  4/12  POS4"""
    filled = int(width * done / total) if total else width
    bar = "#" * filled + "-" * (width - filled)
    print(f"\n[{bar}] {done:>{len(str(total))}}/{total}  {label}", flush=True)


def run_step(name, cmd, cwd, timeout, env: PipelineEnv):
    """Run one program and show that it is running.
    In a terminal the line shows a live timer while the program runs."""
    start_clock = datetime.now().strftime("%H:%M:%S")
    t0 = time.time()
    live = _live_output() and not env.debug
    stop = threading.Event()

    def ticker():
        spin = "|/-\\"
        i = 0
        while not stop.wait(0.5):
            elapsed = _fmt_duration(time.time() - t0)
            sys.stdout.write(f"\r  [{start_clock}] {name:<10} running {spin[i % 4]} {elapsed:<12}")
            sys.stdout.flush()
            i += 1

    if live:
        sys.stdout.write(f"  [{start_clock}] {name:<10} running ...")
        sys.stdout.flush()
        th = threading.Thread(target=ticker, daemon=True)
        th.start()
    else:
        print(f"  [{start_clock}] {name:<10} running ...", flush=True)

    ok, rc, timed_out = run_cmd(cmd, cwd=cwd, timeout=timeout, env=env)

    if live:
        stop.set()
        th.join()
        sys.stdout.write("\r" + " " * 60 + "\r")   # clear the live line

    took = _fmt_duration(time.time() - t0)
    now = datetime.now().strftime("%H:%M:%S")
    if ok:
        print(f"  [{now}] {name:<10} done ({took})", flush=True)
    elif timed_out:
        print(f"  [{now}] {name:<10} TIMED OUT after {took}", flush=True)
    else:
        print(f"  [{now}] {name:<10} FAILED (exit code {rc}, {took})", flush=True)
    return ok, rc, timed_out


def write_summary_header(summary_path):
    os.makedirs(os.path.dirname(summary_path), exist_ok=True)
    with open(summary_path, "w") as f:
        f.write("ID;CRYSTAL;RES;Rfree\n")


def append_summary_line(summary_path, dataset_id, cryst, res, rfree):
    with open(summary_path, "a") as f:
        f.write(f"{dataset_id};{cryst};{res};{rfree}\n")


def parse_final_pdb(final_pdb):
    """
    Read CRYST1 line, high resolution limit and overall Rfree from a
    DIMPLE/REFMAC final.pdb. Returns (cryst, res, rfree); missing values are "".
    Only the overall values are taken (not the highest-resolution-bin ones,
    which also contain the words 'RESOLUTION RANGE HIGH' / 'FREE R VALUE').
    """
    cryst = res = rfree = ""
    if not final_pdb or not os.path.isfile(final_pdb):
        return cryst, res, rfree
    try:
        with open(final_pdb) as f:
            for line in f:
                if not cryst and line.startswith("CRYST1"):
                    cryst = line.strip()
                elif not res and re.match(r"REMARK\s+3\s+RESOLUTION RANGE HIGH", line):
                    res = line.split(":", 1)[1].strip()
                elif not rfree and re.match(r"REMARK\s+3\s+FREE R VALUE\s*:", line):
                    rfree = line.split(":", 1)[1].strip()
    except Exception:
        pass
    return cryst, res, rfree


def print_counter(counts, env: PipelineEnv):
    print(f"\n{'='*52}")
    print(f"  XDS:    {counts['xds_ok']:>4} OK   /  {counts['xds_fail']:>4} FAILED")
    print(f"  CCP4:   {counts['ccp4_ok']:>4} OK   /  {counts['ccp4_fail']:>4} FAILED")
    if env.dimple_pdb is not None:
        print(f"  DIMPLE: {counts['dimple_ok']:>4} OK   /  {counts['dimple_fail']:>4} FAILED")
        print(f"  Blobs:  {counts['blobs_found']:>4} dataset(s) with potential ligand density")
    print(f"{'='*52}\n")


# ============================================================
# DATASET HANDLING
# ============================================================

@dataclass
class Dataset:
    processing_dir: str
    dataset_dir: str
    dataset_rel: str
    dataset_id: str


def derive_dataset_info_from_xds_dir(xds_dir, root_dir) -> Dataset:
    dataset_dir = os.path.dirname(xds_dir)
    dataset_rel = os.path.relpath(dataset_dir, root_dir)
    dataset_id = dataset_rel.replace(os.sep, "_")
    return Dataset(
        processing_dir=xds_dir,
        dataset_dir=dataset_dir,
        dataset_rel=dataset_rel,
        dataset_id=dataset_id,
    )


# ============================================================
# XDS HANDLING
# ============================================================

def find_name_template_in_raw_data(raw_base, dataset_rel, prefix_hint=None):
    search_root = os.path.join(raw_base, dataset_rel)
    if not os.path.isdir(search_root):
        raise FileNotFoundError(f"Raw dataset directory not found: {search_root}")

    for root, _, files in walk_sorted(search_root):
        for file in files:
            if file.endswith(".cbf.gz") and (prefix_hint is None or file.startswith(prefix_hint)):
                m = re.search(r"_(\d+)\.cbf\.gz$", file)
                if not m:
                    continue
                # one '?' per digit, so 4-, 5- or 6-digit image numbers all work
                wildcard_file = file[:m.start(1)] + "?" * len(m.group(1)) + ".cbf.gz"
                return os.path.join(root, wildcard_file)

    raise FileNotFoundError(f"No matching .cbf.gz found under: {search_root}")


def transform_xds_inp_auto_template(
    inp,
    raw_base,
    dataset_rel,
    prefix_hint=None,
    space_group_number=None,
    unit_cell_constants=None,
    data_range=None,
    spot_range=None,
    detector_type=None,
    cpu_cores=None,
):
    name_template = find_name_template_in_raw_data(raw_base, dataset_rel, prefix_hint)
    n_jobs, n_threads = split_cpu_cores(resolve_cpu_cores(cpu_cores))

    # Keep an untouched copy of the original XDS.INP and always start from it,
    # so changes from earlier runs (e.g. the low-indexing retry) don't pile up.
    backup = inp.replace("XDS.INP", "XDS_org.INP")
    if not os.path.exists(backup):
        shutil.copy2(inp, backup)
    with open(backup, "r") as f:
        lines = f.readlines()

    new_lines = []
    has_sg = False
    has_uc = False
    has_detector = False
    has_procs = False
    has_jobs = False

    for line in lines:
        s = line.lstrip()

        if s.startswith("MAXIMUM_NUMBER_OF_PROCESSORS="):
            if not has_procs:
                new_lines.append(f"MAXIMUM_NUMBER_OF_PROCESSORS= {n_threads}\n")
            has_procs = True
            continue

        if s.startswith("MAXIMUM_NUMBER_OF_JOBS="):
            if not has_jobs:
                new_lines.append(f"MAXIMUM_NUMBER_OF_JOBS= {n_jobs}\n")
            has_jobs = True
            continue

        if s.startswith("JOB="):
            new_lines.append("JOB= XYCORR INIT COLSPOT IDXREF DEFPIX INTEGRATE CORRECT\n")
            continue

        if s.startswith("NAME_TEMPLATE_OF_DATA_FRAMES="):
            new_lines.append(f"NAME_TEMPLATE_OF_DATA_FRAMES= {name_template}\n")
            continue

        if s.startswith("DETECTOR="):
            has_detector = True
            if detector_type is not None:
                new_lines.append(f"DETECTOR= {detector_type}\n")
                if detector_type.upper() == "EIGER":
                    new_lines.append("MINIMUM_VALID_PIXEL_VALUE=0 OVERLOAD= 239990\n")
            else:
                new_lines.append(line)
            continue

        if detector_type is not None and (
            s.startswith("MINIMUM_VALID_PIXEL_VALUE=") or s.startswith("OVERLOAD=")
        ):
            continue

        if s.startswith("FRIEDEL'S_LAW="):
            new_lines.append("FRIEDEL'S_LAW=TRUE\n")
            continue

        if s.startswith("GENERIC_LIB=") or s.startswith("LIB="):
            continue

        if s.startswith("SPOT_RANGE=") and spot_range:
            new_lines.append(f"SPOT_RANGE= {spot_range}\n")
            continue

        if s.startswith("DATA_RANGE=") and data_range:
            new_lines.append(f"DATA_RANGE= {data_range}\n")
            continue

        if s.startswith("SPACE_GROUP_NUMBER="):
            has_sg = True

        if s.startswith("UNIT_CELL_CONSTANTS="):
            has_uc = True

        new_lines.append(line)

    if not has_procs:
        new_lines.append(f"MAXIMUM_NUMBER_OF_PROCESSORS= {n_threads}\n")
    if not has_jobs:
        new_lines.append(f"MAXIMUM_NUMBER_OF_JOBS= {n_jobs}\n")

    if detector_type is not None and not has_detector:
        new_lines.append(f"\nDETECTOR= {detector_type}\n")
        if detector_type.upper() == "EIGER":
            new_lines.append("MINIMUM_VALID_PIXEL_VALUE=0 OVERLOAD= 239990\n")

    if space_group_number is not None and not has_sg:
        new_lines.append(f"\nSPACE_GROUP_NUMBER= {space_group_number}\n")

    if unit_cell_constants is not None and not has_uc:
        new_lines.append(f"UNIT_CELL_CONSTANTS= {unit_cell_constants}\n")

    with open(inp, "w") as f:
        f.writelines(new_lines)

    return True


def xds_failed_due_to_low_indexing(folder):
    lp = os.path.join(folder, "IDXREF.LP")
    if not os.path.isfile(lp):
        return False
    try:
        with open(lp) as f:
            txt = f.read()
    except Exception:
        return False
    return "INSUFFICIENT PERCENTAGE" in txt and "INDEXED REFLECTIONS" in txt


def patch_job_defpix_integrate_correct(xds_inp_path):
    with open(xds_inp_path) as f:
        lines = f.readlines()

    new_lines = []
    replaced = False
    for line in lines:
        if line.lstrip().startswith("JOB="):
            new_lines.append("JOB= DEFPIX INTEGRATE CORRECT\n")
            replaced = True
        else:
            new_lines.append(line)

    if not replaced:
        new_lines.append("\nJOB= DEFPIX INTEGRATE CORRECT\n")

    shutil.copy2(xds_inp_path, xds_inp_path.replace("XDS.INP", "XDS_before_retry.INP"))
    with open(xds_inp_path, "w") as f:
        f.writelines(new_lines)


def run_xds(folder, env: PipelineEnv):
    # Remove outputs of earlier runs, so an old XDS_ASCII.HKL is not mistaken
    # for success and an old IDXREF.LP does not trigger a retry by mistake.
    for old in ("XDS_ASCII.HKL", "IDXREF.LP"):
        try:
            os.remove(os.path.join(folder, old))
        except FileNotFoundError:
            pass

    ok, rc, timed_out = run_step(
        "XDS",
        ["bash", "-lc", f'xds_par > "{log_file(folder, "XDS_run.log", env)}" 2>&1'],
        cwd=folder,
        timeout=env.xds_timeout,
        env=env,
    )

    xds_ascii = os.path.join(folder, "XDS_ASCII.HKL")
    if ok and os.path.isfile(xds_ascii):
        return True

    if xds_failed_due_to_low_indexing(folder):
        folder_name = os.path.basename(os.path.abspath(folder))
        print(f"Low indexing stop for '{folder_name}'; retrying with JOB= DEFPIX INTEGRATE CORRECT")
        try:
            patch_job_defpix_integrate_correct(os.path.join(folder, "XDS.INP"))
        except Exception as e:
            print(f"  Failed to patch XDS.INP: {e}")
            return False

        ok2, rc2, timed_out2 = run_step(
            "XDS retry",
            ["bash", "-lc", f'xds_par > "{log_file(folder, "XDS_retry.log", env)}" 2>&1'],
            cwd=folder,
            timeout=env.xds_timeout,
            env=env,
        )
        if ok2 and os.path.isfile(xds_ascii):
            return True

        print(f"XDS retry failed for '{folder_name}'")
        print(f"  Check: {log_file(folder, 'XDS_retry.log', env)}")
        return False

    folder_name = os.path.basename(os.path.abspath(folder))
    print(f"XDS failed for '{folder_name}'")
    print(f"  Check: {log_file(folder, 'XDS_run.log', env)}")
    return False


# ============================================================
# CCP4 / AIMLESS PIPELINE
# ============================================================

def parse_aimless_summary(log_path):
    space_group = "UNKNOWN"
    high_res = "UNKNOWN"

    try:
        with open(log_path, "r") as f:
            text = f.read()
    except FileNotFoundError:
        return space_group, high_res

    sg_matches = list(re.finditer(r"Space\s+group\s*[:=]\s*(.+)", text))
    if sg_matches:
        sg_line = sg_matches[-1].group(1).strip()
        sg_line = re.sub(r"\(.*?\)", "", sg_line).strip()
        space_group = sg_line

    res_matches = list(re.finditer(r"High\s+resolution\s+limit\s+([0-9.]+)", text))
    if not res_matches:
        res_matches = list(re.finditer(r"Resolution\s+range\s+[0-9.]+\s+to\s+([0-9.]+)", text))
    if res_matches:
        high_res = res_matches[-1].group(1)

    return space_group, high_res


def run_ccp4_pipeline(folder, env: PipelineEnv, input_mode="hkl", hklin_path=None):
    """
    input_mode:
      - "hkl": use HKL → pointless + aimless + ctruncate + freerflag.
      - "mtz": use MTZ → aimless + ctruncate + freerflag.
    Each program is run as its own step so you can see which one is running.
    """
    if input_mode == "hkl":
        if hklin_path is None:
            hklin_path = os.path.join(folder, "XDS_ASCII.HKL")
        aimless_in = "XDS_ASCII.mtz"
        to_remove = "XDS_ASCII.mtz Merged.mtz Truncate.mtz Final_with_FreeR.mtz XDS.xml"
    elif input_mode == "mtz":
        if hklin_path is None:
            hklin_path = os.path.join(folder, "XDS_ASCII.mtz")
        aimless_in = hklin_path
        to_remove = "Merged.mtz Truncate.mtz Final_with_FreeR.mtz XDS.xml"
    else:
        raise ValueError(f"Unknown input_mode='{input_mode}'")

    if not os.path.isfile(hklin_path):
        return None

    setup = (
        f'source "{env.ccp4_setup}" && '
        'export CCP4_SCR="$PWD/CCP4_SCRATCH" && mkdir -p "$CCP4_SCR" && '
    )

    # clean old outputs first
    run_cmd(["bash", "-lc", f"rm -f {to_remove}"], cwd=folder, timeout=60, env=env)

    logs = os.path.dirname(log_file(folder, "x", env))
    steps = []
    if input_mode == "hkl":
        steps.append(("pointless", "pointless.log",
                      f'pointless "{hklin_path}" hklout XDS_ASCII.mtz > "{logs}/pointless.log" 2>&1'))
    steps += [
        ("aimless", "aimless.log",
         f'aimless HKLIN "{aimless_in}" HKLOUT Merged.mtz XMLOUT XDS.xml --no-input > "{logs}/aimless.log" 2>&1'),
        ("ctruncate", "ctruncate.log",
         f"ctruncate -mtzin Merged.mtz -mtzout Truncate.mtz -colin '/*/*/[IMEAN,SIGIMEAN]' > \"{logs}/ctruncate.log\" 2>&1"),
        ("freerflag", "freerflag.log",
         f'freerflag HKLIN Truncate.mtz HKLOUT Final_with_FreeR.mtz > "{logs}/freerflag.log" 2>&1 << EOF\n'
         'FREERFRAC 0.05\n'
         'END\n'
         'EOF'),
    ]

    folder_name = os.path.basename(os.path.abspath(folder))
    for name, log, cmd in steps:
        ok, rc, timed_out = run_step(name, ["bash", "-lc", setup + cmd],
                                     cwd=folder, timeout=env.ccp4_timeout, env=env)
        if not ok:
            print(f"CCP4 pipeline failed for '{folder_name}' at {name}")
            print(f"  Check: {os.path.join(logs, log)}")
            return None

    return parse_aimless_summary(os.path.join(logs, "aimless.log"))


# ============================================================
# DIMPLE
# ============================================================

def parse_dimple_blobs(folder, env: PipelineEnv):
    log_path = find_log(folder, "dimple.log", env)
    if not os.path.isfile(log_path):
        return -1
    try:
        with open(log_path) as f:
            text = f.read()
    except Exception:
        return -1

    # DIMPLE's find-blobs step prints e.g. "Blob scores: 608 265 200 191"
    # (one score per blob found); take the last such line.
    scores = re.findall(r"Blob scores:([0-9.\s]*)$", text, re.IGNORECASE | re.MULTILINE)
    if scores:
        return len(scores[-1].split())
    match = re.search(r"blobs?:\s*(\d+)", text, re.IGNORECASE)
    if match:
        return int(match.group(1))
    if re.search(r"no blobs", text, re.IGNORECASE):
        return 0
    return -1


def run_dimple(folder, pdb, outdir, env: PipelineEnv):
    mtz = os.path.join(folder, "Final_with_FreeR.mtz")
    folder_name = os.path.basename(os.path.abspath(folder))

    if not os.path.isfile(mtz):
        print(f"DIMPLE skipped for '{folder_name}': Final_with_FreeR.mtz not found")
        return False, -1, None

    if not os.path.isfile(pdb):
        print(f"DIMPLE skipped for '{folder_name}': PDB not found at {pdb}")
        return False, -1, None

    bash_cmd = (
        f'source "{env.ccp4_setup}" && '
        f'dimple {env.dimple_extra_args} "{mtz}" "{pdb}" "{outdir}" > "{log_file(folder, "dimple.log", env)}" 2>&1'
    )

    ok, rc, timed_out = run_step(
        "DIMPLE",
        ["bash", "-lc", bash_cmd],
        cwd=folder,
        timeout=env.dimple_timeout,
        env=env,
    )

    if not ok:
        reason = "timed out" if timed_out else f"exit code {rc}"
        print(f"DIMPLE failed for '{folder_name}' ({reason})")
        print(f"  Check: {log_file(folder, 'dimple.log', env)}")
        return False, -1, None

    # First try expected location
    expected_final = os.path.join(folder, outdir, "final.pdb")
    final_pdb = expected_final if os.path.isfile(expected_final) else None

    # Fallback: shallow search under folder (flexible)
    if final_pdb is None:
        candidates = []
        for root, _, files in os.walk(folder):
            if "final.pdb" in files:
                candidates.append(os.path.join(root, "final.pdb"))
        if not candidates:
            print(f"DIMPLE finished but final.pdb missing for '{folder_name}'")
            print(f"  Expected at: {expected_final}")
            print(f"  Check: {log_file(folder, 'dimple.log', env)}")
            return False, -1, None
        # If multiple, pick the shortest/closest path deterministically
        candidates.sort(key=len)
        final_pdb = candidates[0]
        print(f"Using final.pdb at {final_pdb}")

    blobs = parse_dimple_blobs(folder, env)
    blob_str = str(blobs) if blobs >= 0 else "unknown"
    print(f"DIMPLE OK for '{folder_name}' -> blobs: {blob_str}")
    return True, blobs, final_pdb

# ============================================================
# PIPELINE MODES
# ============================================================

def process_datasets(dataset_dirs, env: PipelineEnv, process_one):
    """Run process_one(ds, failures) for every dataset folder.
    An unexpected error in one dataset is logged and that dataset is skipped,
    so the rest of the batch still runs. Ctrl-C still stops everything.
    Returns the list of (dataset_id, reason) for datasets that failed."""
    failures = []
    total = len(dataset_dirs)
    for n, subdir in enumerate(dataset_dirs, 1):
        ds = derive_dataset_info_from_xds_dir(subdir, env.root_dir)
        progress_bar(n - 1, total, f"now: {ds.dataset_id}")
        try:
            process_one(ds, failures)
        except KeyboardInterrupt:
            raise
        except Exception as e:
            print(f"UNEXPECTED ERROR for '{ds.dataset_id}': {type(e).__name__}: {e}")
            try:
                err_log = log_file(ds.processing_dir, "pipeline_error.log", env)
                with open(err_log, "w") as f:
                    traceback.print_exc(file=f)
                print(f"  Details: {err_log}")
            except Exception:
                traceback.print_exc()
            print("  Skipping this dataset and continuing with the next one.")
            failures.append((ds.dataset_id, f"unexpected error ({type(e).__name__}: {e})"))
    progress_bar(total, total, "finished")
    return failures


def print_failures(failures):
    if not failures:
        print("All datasets finished without errors.\n")
        return
    print(f"{len(failures)} dataset(s) failed or were skipped:")
    for dataset_id, reason in failures:
        print(f"  - {dataset_id}: {reason}")
    print()


def full_pipeline(env: PipelineEnv):
    print(f"\n=== FULL MODE: Starting batch processing in: {env.root_dir} ===")
    jobs, threads = split_cpu_cores(resolve_cpu_cores(env.cpu_cores))
    print(f"    XDS will use {jobs * threads} CPU core(s): {jobs} job(s) x {threads} thread(s)\n")
    write_summary_header(env.summary_file)

    counts = {"xds_ok": 0, "xds_fail": 0, "ccp4_ok": 0, "ccp4_fail": 0,
              "dimple_ok": 0, "dimple_fail": 0, "blobs_found": 0}

    dataset_dirs = [d for d, _, f in walk_sorted(env.root_dir, [env.pandda_run_dir])
                    if "XDS.INP" in f]
    print(f"Found {len(dataset_dirs)} dataset(s).")

    def process_one(ds, failures):
        print(f"\n--- Dataset: {ds.dataset_id} ---")
        print(f"    Processing dir: {ds.processing_dir}")
        print(f"    Raw lookup dir: {os.path.join(env.raw_data_base_dir, ds.dataset_rel)}")

        try:
            transform_xds_inp_auto_template(
                os.path.join(ds.processing_dir, "XDS.INP"),
                env.raw_data_base_dir,
                ds.dataset_rel,
                env.prefix_hint,
                env.space_group_number,
                env.unit_cell_constants,
                env.data_range,
                env.spot_range,
                env.detector_type,
                env.cpu_cores,
            )
        except Exception as e:
            print(f"XDS.INP modification failed for '{ds.dataset_id}': {e}")
            counts["xds_fail"] += 1
            failures.append((ds.dataset_id, f"XDS.INP modification failed ({e})"))
            return

        if not run_xds(ds.processing_dir, env):
            counts["xds_fail"] += 1
            failures.append((ds.dataset_id, "XDS failed"))
            return
        counts["xds_ok"] += 1

        result = run_ccp4_pipeline(ds.processing_dir, env, input_mode="hkl")
        if result is None:
            counts["ccp4_fail"] += 1
            failures.append((ds.dataset_id, "CCP4 failed"))
            return
        counts["ccp4_ok"] += 1

        sg, aimless_res = result
        run_dimple_and_summarise(ds, env, counts, failures, aimless_res)

    failures = process_datasets(dataset_dirs, env, process_one)
    print(f"\nSummary written to: {env.summary_file}")
    print_counter(counts, env)
    print_failures(failures)


def run_dimple_and_summarise(ds, env: PipelineEnv, counts, failures, aimless_res):
    """Run DIMPLE (if DIMPLE_PDB is set) and add the dataset to summary.txt."""
    final_pdb = None
    if env.dimple_pdb is not None:
        dimple_ok, blobs, final_pdb = run_dimple(ds.processing_dir, env.dimple_pdb, env.dimple_outdir, env)
        if dimple_ok:
            counts["dimple_ok"] += 1
            if blobs > 0:
                counts["blobs_found"] += 1
        else:
            counts["dimple_fail"] += 1
            failures.append((ds.dataset_id, "DIMPLE failed"))

    cryst, res, rfree = parse_final_pdb(final_pdb)
    if not res and aimless_res != "UNKNOWN":
        res = aimless_res   # fall back to aimless resolution if no DIMPLE result
    append_summary_line(env.summary_file, ds.dataset_id, cryst, res, rfree)


def aimless_only(env: PipelineEnv):
    print(f"\n=== AIMLESS-ONLY MODE: Searching under: {env.root_dir} ===\n")
    write_summary_header(env.summary_file)

    counts = {"xds_ok": 0, "xds_fail": 0, "ccp4_ok": 0, "ccp4_fail": 0,
              "dimple_ok": 0, "dimple_fail": 0, "blobs_found": 0}

    if env.aimless_input_file.lower().endswith(".hkl"):
        input_mode = "hkl"
    elif env.aimless_input_file.lower().endswith(".mtz"):
        input_mode = "mtz"
    else:
        raise ValueError(f"AIMLESS_INPUT_FILE must be .hkl or .mtz, got '{env.aimless_input_file}'")

    dataset_dirs = [d for d, _, f in walk_sorted(env.root_dir, [env.pandda_run_dir])
                    if env.aimless_input_file in f]
    print(f"Found {len(dataset_dirs)} dataset(s).")

    def process_one(ds, failures):
        print(f"\n--- CCP4-only dataset: {ds.dataset_id} ---")

        hklin_path = os.path.join(ds.processing_dir, env.aimless_input_file)
        result = run_ccp4_pipeline(ds.processing_dir, env, input_mode=input_mode, hklin_path=hklin_path)
        if result is None:
            counts["ccp4_fail"] += 1
            failures.append((ds.dataset_id, "CCP4 failed"))
            return
        counts["ccp4_ok"] += 1

        sg, aimless_res = result
        run_dimple_and_summarise(ds, env, counts, failures, aimless_res)

    failures = process_datasets(dataset_dirs, env, process_one)
    print(f"\nSummary written to: {env.summary_file}")
    print_counter(counts, env)
    print_failures(failures)


def dimple_only(env: PipelineEnv):
    if env.dimple_pdb is None:
        print("ERROR: DIMPLE_PDB must be set for dimple-only mode.")
        return

    print(f"\n=== DIMPLE-ONLY MODE: Searching under: {env.root_dir} ===\n")
    write_summary_header(env.summary_file)

    counts = {"xds_ok": 0, "xds_fail": 0, "ccp4_ok": 0, "ccp4_fail": 0,
              "dimple_ok": 0, "dimple_fail": 0, "blobs_found": 0}

    dataset_dirs = [d for d, _, f in walk_sorted(env.root_dir, [env.pandda_run_dir])
                    if "Final_with_FreeR.mtz" in f]
    print(f"Found {len(dataset_dirs)} dataset(s).")

    def process_one(ds, failures):
        print(f"\n--- DIMPLE-only dataset: {ds.dataset_id} ---")
        sg, aimless_res = parse_aimless_summary(find_log(ds.processing_dir, "aimless.log", env))
        run_dimple_and_summarise(ds, env, counts, failures, aimless_res)

    failures = process_datasets(dataset_dirs, env, process_one)
    print(f"\nSummary written to: {env.summary_file}")
    print_counter(counts, env)
    print_failures(failures)


def _find_file(folder, outdir, filename, skip_dir=None):
    """Look for filename in folder/outdir first, then anywhere under folder."""
    expected = os.path.join(folder, outdir, filename)
    if os.path.isfile(expected):
        return expected
    candidates = []
    for root, dirs, files in os.walk(folder):
        if skip_dir:
            dirs[:] = [d for d in dirs
                       if os.path.abspath(os.path.join(root, d)) != os.path.abspath(skip_dir)]
        if filename in files:
            candidates.append(os.path.join(root, filename))
    if not candidates:
        return None
    candidates.sort(key=len)
    return candidates[0]


def _space_group_from_cryst(cryst):
    # CRYST1 record: space group is in columns 56-66
    return " ".join(cryst[55:66].split()).upper() if cryst else ""


def passes_pandda_filter(cryst, res, rfree, env: PipelineEnv):
    """Returns (passed, reason_if_not)."""
    if env.pandda_space_group is not None:
        sg = _space_group_from_cryst(cryst)
        wanted = " ".join(env.pandda_space_group.split()).upper()
        if sg != wanted:
            return False, f"space group '{sg or 'unknown'}' != '{wanted}'"
    if env.pandda_res_cutoff is not None:
        try:
            if float(res) > env.pandda_res_cutoff:
                return False, f"resolution {res} > {env.pandda_res_cutoff}"
        except ValueError:
            return False, "resolution unknown"
    if env.pandda_rfree_cutoff is not None:
        try:
            if float(rfree) > env.pandda_rfree_cutoff:
                return False, f"Rfree {rfree} > {env.pandda_rfree_cutoff}"
        except ValueError:
            return False, "Rfree unknown"
    return True, ""


def pandda_copy(env: PipelineEnv):
    print(f"\n=== PANDDA-COPY MODE: Searching under: {env.root_dir} ===")
    print(f"    Filter: space group = {env.pandda_space_group or 'any'}, "
          f"resolution <= {env.pandda_res_cutoff or 'any'}, Rfree <= {env.pandda_rfree_cutoff or 'any'}")
    print(f"    Destination: {env.pandda_run_dir}\n")

    os.makedirs(env.pandda_run_dir, exist_ok=True)
    write_summary_header(env.pandda_filtered_file)

    n = {"copied": 0, "filtered": 0, "missing": 0}
    pandda_abs = os.path.abspath(env.pandda_run_dir)

    dataset_dirs = [d for d, _, f in walk_sorted(env.root_dir, [env.pandda_run_dir])
                    if "Merged.mtz" in f]
    print(f"Found {len(dataset_dirs)} dataset(s).")

    def process_one(ds, failures):
        merged_mtz = os.path.join(ds.processing_dir, "Merged.mtz")
        final_pdb = _find_file(ds.processing_dir, env.dimple_outdir, "final.pdb", pandda_abs)
        final_mtz = _find_file(ds.processing_dir, env.dimple_outdir, "final.mtz", pandda_abs)

        if final_pdb is None or final_mtz is None:
            print(f"Skipped '{ds.dataset_id}': final.pdb / final.mtz not found (did DIMPLE run?)")
            n["missing"] += 1
            failures.append((ds.dataset_id, "no DIMPLE output (final.pdb / final.mtz)"))
            return

        cryst, res, rfree = parse_final_pdb(final_pdb)
        ok, reason = passes_pandda_filter(cryst, res, rfree, env)
        if not ok:
            print(f"Filtered out '{ds.dataset_id}': {reason}")
            n["filtered"] += 1
            return

        dest = os.path.join(env.pandda_run_dir, ds.dataset_id)
        os.makedirs(dest, exist_ok=True)
        for src in (merged_mtz, final_mtz, final_pdb):
            shutil.copy2(src, dest)
        append_summary_line(env.pandda_filtered_file, ds.dataset_id, cryst, res, rfree)
        print(f"Copied '{ds.dataset_id}' -> {dest}")
        n["copied"] += 1

    failures = process_datasets(dataset_dirs, env, process_one)
    print(f"\nFiltered list written to: {env.pandda_filtered_file}")
    print(f"\n{'='*52}")
    print(f"  Copied to PanDDA_run:      {n['copied']:>4}")
    print(f"  Did not pass filter:       {n['filtered']:>4}")
    print(f"  Missing DIMPLE output:     {n['missing']:>4}")
    print(f"{'='*52}\n")
    print_failures(failures)


# ============================================================
# MAIN
# ============================================================

def run_mode(mode, env: PipelineEnv):
    modes = {"full": full_pipeline, "aimless-only": aimless_only,
             "dimple-only": dimple_only, "pandda-copy": pandda_copy}
    if mode not in modes:
        print(f"ERROR: Unknown MODE='{mode}'. Use 'full', 'aimless-only', 'dimple-only', or 'pandda-copy'.")
        return
    modes[mode](env)
    if env.pandda_copy_after and mode != "pandda-copy":
        if env.dimple_pdb is None:
            print("PANDDA_COPY_AFTER is True, but DIMPLE_PDB is None, so there is "
                  "no DIMPLE output to copy. Skipping the PanDDA copy.")
        else:
            print("PANDDA_COPY_AFTER = True: now copying datasets for PanDDA.")
            pandda_copy(env)


if __name__ == "__main__":
    print("\n====================================================")
    print("  WARNING")
    print("  Do NOT move, rename, or delete files or folders")
    print("  under the raw or processed data roots")
    print("  while this script is running.")
    print("====================================================\n")

    problems = check_output_locations(ENV)
    if problems:
        print("ERROR: output would not go into the processed data folder:")
        for p in problems:
            print(f"  - {p}")
        print("Fix the USER CONFIGURATION section and run again.")
        sys.exit(1)

    run_mode(MODE, ENV)

