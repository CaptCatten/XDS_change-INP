import os
import re
import shutil
import subprocess
from dataclasses import dataclass

# ============================================================
# USER CONFIGURATION
# If you do not want to change a parameter, leave as None.
# Paths should be absolute.
# When naming files or folders please do not use spaces or hyphens.
# Underscore is the safest option as always.
# DO NOT MOVE ANY FILES OR FOLDERS THAT THIS SCRIPT IS WORKING ON
# WHILE IT IS RUNNING.
# ============================================================

# Path of your raw data root directory, grouped by dataset id
RAW_DATA_BASE_DIR = "/path/to/raw_data/CC138A/"

# Path of your processed data set (contains XDS.INP, XDS_ASCII.HKL, etc.)
ROOT_DIR = "/path/to/process/data/"

# If your dataset has a common prefix, or you have a unique identifier
# you want to restrict to, set it here (e.g. "TRIM72_"). Otherwise leave as None.
PREFIX_HINT = None

# Optional space group / cell (if known).
# If you change one, change the other too, or XDS will produce an error.
SPACE_GROUP_NUMBER = None
UNIT_CELL_CONSTANTS = None

DATA_RANGE = "1 3600"
SPOT_RANGE = "1 3600"
DETECTOR_TYPE = "EIGER"   # "EIGER", "PILATUS", or None

# Path to CCP4 setup script for pointless/aimless/ctruncate/freerflag.
# On the work station this is usually:
#   "/usr/local/ccp4/ccp4-8.0/bin/ccp4.setup-sh"
# If self install it is most likely:
#   "/opt/xtal/ccp4-9/bin/ccp4.setup-sh"
CCP4_SETUP = "/opt/xtal/ccp4-9/bin/ccp4.setup-sh"

DIMPLE_PDB = "/path/to/reference_model.pdb"   # None to skip DIMPLE
DIMPLE_OUTDIR = "dimple_out"

# Pipeline mode: "full", "aimless-only", or "dimple-only"
MODE = "full"

# Timeouts (seconds)
XDS_TIMEOUT_SECONDS = 3600
CCP4_TIMEOUT_SECONDS = 1800
DIMPLE_TIMEOUT_SECONDS = 3600

# Summary file
SUMMARY_FILE = os.path.join(ROOT_DIR, "summary.txt")

# In aimless-only mode: which file triggers CCP4?
#   - *.HKL  -> start from HKL, run pointless + aimless.
#   - *.mtz  -> start from MTZ, run aimless only.
AIMLESS_INPUT_FILE = "XDS_ASCII.HKL"

# Show subprocess output if True
DEBUG = False

# ============================================================
# ===== DO NOT CHANGE ANYTHING FROM THIS POINT ONWARDS =======
# ============================================================
# If you do and things break, I might not know how to fix it.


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
    xds_timeout: int
    ccp4_timeout: int
    dimple_timeout: int
    summary_file: str
    aimless_input_file: str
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
    xds_timeout=XDS_TIMEOUT_SECONDS,
    ccp4_timeout=CCP4_TIMEOUT_SECONDS,
    dimple_timeout=DIMPLE_TIMEOUT_SECONDS,
    summary_file=SUMMARY_FILE,
    aimless_input_file=AIMLESS_INPUT_FILE,
    debug=DEBUG,
)


# ============================================================
# UTILS
# ============================================================

@dataclass
class CmdResult:
    ok: bool
    returncode: int
    timed_out: bool


def run_cmd(cmd, cwd, timeout, env: PipelineEnv) -> CmdResult:
    stream = None if env.debug else subprocess.DEVNULL
    try:
        p = subprocess.run(
            cmd,
            cwd=cwd,
            stdout=stream,
            stderr=stream,
            text=True,
            timeout=timeout,
        )
        return CmdResult(p.returncode == 0, p.returncode, False)
    except subprocess.TimeoutExpired:
        return CmdResult(False, 124, True)
    except Exception:
        return CmdResult(False, 125, False)


def run_bash(script: str, cwd: str, timeout: int, env: PipelineEnv) -> CmdResult:
    return run_cmd(["bash", "-lc", script], cwd=cwd, timeout=timeout, env=env)


def new_counts() -> dict:
    return {
        "xds_ok": 0, "xds_fail": 0,
        "ccp4_ok": 0, "ccp4_fail": 0,
        "dimple_ok": 0, "dimple_fail": 0,
        "blobs_found": 0,
    }


def write_summary_header(summary_path):
    os.makedirs(os.path.dirname(summary_path), exist_ok=True)
    with open(summary_path, "w") as f:
        f.write("dataset\tspace_group\tresolution_A\tdimple_ok\tblobs\n")


def append_summary_line(summary_path, dataset_id, space_group, resolution, dimple_ok, blobs):
    with open(summary_path, "a") as f:
        f.write(f"{dataset_id}\t{space_group}\t{resolution}\t{dimple_ok}\t{blobs}\n")


def print_counter(counts, env: PipelineEnv):
    print(f"\n{'=' * 52}")
    print(f"  XDS:    {counts['xds_ok']:>4} OK   /  {counts['xds_fail']:>4} FAILED")
    print(f"  CCP4:   {counts['ccp4_ok']:>4} OK   /  {counts['ccp4_fail']:>4} FAILED")
    if env.dimple_pdb is not None:
        print(f"  DIMPLE: {counts['dimple_ok']:>4} OK   /  {counts['dimple_fail']:>4} FAILED")
        print(f"  Blobs:  {counts['blobs_found']:>4} dataset(s) with potential ligand density")
    print(f"{'=' * 52}\n")


# ============================================================
# DATASET HANDLING
# ============================================================

@dataclass
class Dataset:
    processing_dir: str
    dataset_dir: str
    dataset_rel: str
    dataset_id: str


def derive_dataset_info(processing_dir, root_dir) -> Dataset:
    dataset_dir = os.path.dirname(processing_dir)
    dataset_rel = os.path.relpath(dataset_dir, root_dir)
    return Dataset(
        processing_dir=processing_dir,
        dataset_dir=dataset_dir,
        dataset_rel=dataset_rel,
        dataset_id=dataset_rel.replace(os.sep, "_"),
    )


def iter_datasets(env: PipelineEnv, trigger_filename: str):
    """Yield a Dataset for every directory under root_dir containing trigger_filename."""
    for subdir, _, files in os.walk(env.root_dir):
        if trigger_filename in files:
            yield derive_dataset_info(subdir, env.root_dir)


# ============================================================
# XDS HANDLING
# ============================================================

def find_name_template_in_raw_data(raw_base, dataset_rel, prefix_hint=None):
    search_root = os.path.join(raw_base, dataset_rel)
    if not os.path.isdir(search_root):
        raise FileNotFoundError(f"Raw dataset directory not found: {search_root}")

    for root, _, files in os.walk(search_root):
        for file in files:
            if file.endswith(".cbf.gz") and (prefix_hint is None or file.startswith(prefix_hint)):
                wildcard_file = re.sub(r"_(\d+)\.cbf\.gz$", r"_?????.cbf.gz", file)
                return os.path.join(root, wildcard_file)

    raise FileNotFoundError(f"No matching .cbf.gz found under: {search_root}")


def prepare_xds_inp(inp, ds: Dataset, env: PipelineEnv):
    """Rewrite XDS.INP in place: data-frame template, detector, ranges, space group."""
    name_template = find_name_template_in_raw_data(
        env.raw_data_base_dir, ds.dataset_rel, env.prefix_hint
    )
    detector = env.detector_type

    with open(inp, "r") as f:
        lines = f.readlines()

    new_lines = []
    has_sg = False
    has_uc = False
    has_detector = False

    for line in lines:
        s = line.lstrip()

        if s.startswith("NAME_TEMPLATE_OF_DATA_FRAMES="):
            new_lines.append(f"NAME_TEMPLATE_OF_DATA_FRAMES= {name_template}\n")
            continue

        if s.startswith("DETECTOR="):
            has_detector = True
            if detector is not None:
                new_lines.append(f"DETECTOR= {detector}\n")
                if detector.upper() == "EIGER":
                    new_lines.append("MINIMUM_VALID_PIXEL_VALUE=0 OVERLOAD= 239990\n")
            else:
                new_lines.append(line)
            continue

        if detector is not None and (
            s.startswith("MINIMUM_VALID_PIXEL_VALUE=") or s.startswith("OVERLOAD=")
        ):
            continue

        if s.startswith("FRIEDEL'S_LAW="):
            new_lines.append("FRIEDEL'S_LAW=TRUE\n")
            continue

        if s.startswith("GENERIC_LIB=") or s.startswith("LIB="):
            continue

        if s.startswith("MAXIMUM_NUMBER_OF_JOBS="):
            new_lines.append(line if s.startswith("!") else "!" + line)
            continue

        if s.startswith("SPOT_RANGE=") and env.spot_range:
            new_lines.append(f"SPOT_RANGE= {env.spot_range}\n")
            continue

        if s.startswith("DATA_RANGE=") and env.data_range:
            new_lines.append(f"DATA_RANGE= {env.data_range}\n")
            continue

        if s.startswith("SPACE_GROUP_NUMBER="):
            has_sg = True
        if s.startswith("UNIT_CELL_CONSTANTS="):
            has_uc = True

        new_lines.append(line)

    if detector is not None and not has_detector:
        new_lines.append(f"\nDETECTOR= {detector}\n")
        if detector.upper() == "EIGER":
            new_lines.append("MINIMUM_VALID_PIXEL_VALUE=0 OVERLOAD= 239990\n")

    if env.space_group_number is not None and not has_sg:
        new_lines.append(f"\nSPACE_GROUP_NUMBER= {env.space_group_number}\n")
    if env.unit_cell_constants is not None and not has_uc:
        new_lines.append(f"UNIT_CELL_CONSTANTS= {env.unit_cell_constants}\n")

    backup = inp.replace("XDS.INP", "XDS_org.INP")
    if not os.path.exists(backup):
        shutil.copy2(inp, backup)

    with open(inp, "w") as f:
        f.writelines(new_lines)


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


def run_xds(folder, env: PipelineEnv) -> bool:
    xds_ascii = os.path.join(folder, "XDS_ASCII.HKL")
    folder_name = os.path.basename(os.path.abspath(folder))

    res = run_bash("xds_par > XDS_run.log 2>&1", folder, env.xds_timeout, env)
    if res.ok and os.path.isfile(xds_ascii):
        return True

    if xds_failed_due_to_low_indexing(folder):
        print(f"Low indexing stop for '{folder_name}'; retrying with JOB= DEFPIX INTEGRATE CORRECT")
        try:
            patch_job_defpix_integrate_correct(os.path.join(folder, "XDS.INP"))
        except Exception as e:
            print(f"  Failed to patch XDS.INP: {e}")
            return False

        retry = run_bash("xds_par > XDS_retry.log 2>&1", folder, env.xds_timeout, env)
        if retry.ok and os.path.isfile(xds_ascii):
            return True

        print(f"XDS retry failed for '{folder_name}'")
        print(f"  Check: {os.path.join(folder, 'XDS_retry.log')}")
        return False

    print(f"XDS failed for '{folder_name}'")
    print(f"  Check: {os.path.join(folder, 'XDS_run.log')}")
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
        sg_line = re.sub(r"\(.*?\)", "", sg_matches[-1].group(1)).strip()
        space_group = sg_line

    res_matches = list(re.finditer(r"High\s+resolution\s+limit\s+([0-9.]+)", text))
    if not res_matches:
        res_matches = list(re.finditer(r"Resolution\s+range\s+[0-9.]+\s+to\s+([0-9.]+)", text))
    if res_matches:
        high_res = res_matches[-1].group(1)

    return space_group, high_res


_CCP4_TAIL = (
    "ctruncate -mtzin Merged.mtz -mtzout Truncate.mtz -colin '/*/*/[IMEAN,SIGIMEAN]' "
    "> ctruncate.log 2>&1 && "
    'freerflag HKLIN Truncate.mtz HKLOUT Final_with_FreeR.mtz > freerflag.log 2>&1 << EOF\n'
    'FREERFRAC 0.05\n'
    'END\n'
    'EOF'
)


def _ccp4_script(env: PipelineEnv, input_mode: str, hklin_path: str) -> str:
    setup = (
        f'source "{env.ccp4_setup}" && '
        'export CCP4_SCR="$PWD/CCP4_SCRATCH" && mkdir -p "$CCP4_SCR" && '
    )
    if input_mode == "hkl":
        return (
            setup
            + 'rm -f XDS_ASCII.mtz Merged.mtz Truncate.mtz Final_with_FreeR.mtz XDS.xml && '
            + f'pointless "{hklin_path}" hklout XDS_ASCII.mtz > pointless.log 2>&1 && '
            + 'aimless HKLIN XDS_ASCII.mtz HKLOUT Merged.mtz XMLOUT XDS.xml --no-input '
              '> aimless.log 2>&1 && '
            + _CCP4_TAIL
        )
    if input_mode == "mtz":
        return (
            setup
            + 'rm -f Merged.mtz Truncate.mtz Final_with_FreeR.mtz XDS.xml && '
            + f'aimless HKLIN "{hklin_path}" HKLOUT Merged.mtz XMLOUT XDS.xml --no-input '
              '> aimless.log 2>&1 && '
            + _CCP4_TAIL
        )
    raise ValueError(f"Unknown input_mode='{input_mode}'")


def run_ccp4_pipeline(folder, env: PipelineEnv, input_mode="hkl", hklin_path=None):
    """
    input_mode:
      - "hkl": HKL -> pointless + aimless + ctruncate + freerflag.
      - "mtz": MTZ -> aimless + ctruncate + freerflag.
    Returns (space_group, resolution) on success, or None on failure.
    """
    default_name = "XDS_ASCII.HKL" if input_mode == "hkl" else "XDS_ASCII.mtz"
    hklin_path = hklin_path or os.path.join(folder, default_name)
    if not os.path.isfile(hklin_path):
        return None

    res = run_bash(_ccp4_script(env, input_mode, hklin_path), folder, env.ccp4_timeout, env)
    if not res.ok:
        folder_name = os.path.basename(os.path.abspath(folder))
        print(f"CCP4 pipeline failed for '{folder_name}'")
        print("  Check logs:")
        for log in ("pointless.log", "aimless.log", "ctruncate.log", "freerflag.log"):
            print(f"   - {os.path.join(folder, log)}")
        return None

    return parse_aimless_summary(os.path.join(folder, "aimless.log"))


# ============================================================
# DIMPLE
# ============================================================

def parse_dimple_blobs(folder):
    log_path = os.path.join(folder, "dimple.log")
    if not os.path.isfile(log_path):
        return -1
    try:
        with open(log_path) as f:
            text = f.read()
    except Exception:
        return -1

    match = re.search(r"blobs?:\s*(\d+)", text, re.IGNORECASE)
    if match:
        return int(match.group(1))
    if re.search(r"no blobs", text, re.IGNORECASE):
        return 0
    return -1


def run_dimple(folder, pdb, outdir, env: PipelineEnv) -> int:
    """Return blob count (>= 0) on success, or -1 on failure/skip."""
    mtz = os.path.join(folder, "Final_with_FreeR.mtz")
    folder_name = os.path.basename(os.path.abspath(folder))

    if not os.path.isfile(mtz):
        print(f"DIMPLE skipped for '{folder_name}': Final_with_FreeR.mtz not found")
        return -1
    if not os.path.isfile(pdb):
        print(f"DIMPLE skipped for '{folder_name}': PDB not found at {pdb}")
        return -1

    script = f'source "{env.ccp4_setup}" && dimple "{mtz}" "{pdb}" "{outdir}" > dimple.log 2>&1'
    res = run_bash(script, folder, env.dimple_timeout, env)
    if not res.ok:
        reason = "timed out" if res.timed_out else f"exit code {res.returncode}"
        print(f"DIMPLE failed for '{folder_name}' ({reason})")
        print(f"  Check: {os.path.join(folder, 'dimple.log')}")
        return -1

    expected_final = os.path.join(folder, outdir, "final.pdb")
    final_pdb = expected_final if os.path.isfile(expected_final) else None

    if final_pdb is None:
        candidates = [
            os.path.join(root, "final.pdb")
            for root, _, files in os.walk(folder)
            if "final.pdb" in files
        ]
        if not candidates:
            print(f"DIMPLE finished but final.pdb missing for '{folder_name}'")
            print(f"  Expected at: {expected_final}")
            print(f"  Check: {os.path.join(folder, 'dimple.log')}")
            return -1
        candidates.sort(key=len)
        final_pdb = candidates[0]
        print(f"Using final.pdb at {final_pdb}")

    blobs = parse_dimple_blobs(folder)
    blob_str = str(blobs) if blobs >= 0 else "unknown"
    print(f"DIMPLE OK for '{folder_name}' -> blobs: {blob_str}")
    return blobs


# ============================================================
# SHARED PER-DATASET STEPS
# ============================================================

def run_ccp4_step(ds: Dataset, env: PipelineEnv, counts, input_mode, hklin_path=None):
    """Run the CCP4 pipeline and update counts. Returns (sg, res) or None."""
    result = run_ccp4_pipeline(ds.processing_dir, env, input_mode=input_mode, hklin_path=hklin_path)
    if result is None:
        counts["ccp4_fail"] += 1
        return None
    counts["ccp4_ok"] += 1
    return result


def finalize_dataset(ds: Dataset, env: PipelineEnv, counts, space_group, resolution):
    """Optionally run DIMPLE, then append the summary line."""
    dimple_ok_str = "N/A"
    blobs_str = "N/A"

    if env.dimple_pdb is not None:
        blobs = run_dimple(ds.processing_dir, env.dimple_pdb, env.dimple_outdir, env)
        if blobs >= 0:
            counts["dimple_ok"] += 1
            dimple_ok_str = "OK"
            blobs_str = str(blobs)
            if blobs > 0:
                counts["blobs_found"] += 1
        else:
            counts["dimple_fail"] += 1
            dimple_ok_str = "FAILED"

    append_summary_line(
        env.summary_file, ds.dataset_id, space_group, resolution, dimple_ok_str, blobs_str
    )


# ============================================================
# PIPELINE MODES
# ============================================================

def full_pipeline(env: PipelineEnv):
    print(f"\n=== FULL MODE: Starting batch processing in: {env.root_dir} ===\n")
    write_summary_header(env.summary_file)
    counts = new_counts()

    for ds in iter_datasets(env, "XDS.INP"):
        print(f"\n--- Dataset: {ds.dataset_id} ---")
        print(f"    Processing dir: {ds.processing_dir}")
        print(f"    Raw lookup dir: {os.path.join(env.raw_data_base_dir, ds.dataset_rel)}")

        try:
            prepare_xds_inp(os.path.join(ds.processing_dir, "XDS.INP"), ds, env)
        except Exception as e:
            print(f"XDS.INP modification failed for '{ds.dataset_id}': {e}")
            counts["xds_fail"] += 1
            continue

        if not run_xds(ds.processing_dir, env):
            counts["xds_fail"] += 1
            continue
        counts["xds_ok"] += 1

        result = run_ccp4_step(ds, env, counts, input_mode="hkl")
        if result is None:
            continue
        finalize_dataset(ds, env, counts, *result)

    print(f"\nSummary written to: {env.summary_file}")
    print_counter(counts, env)


def aimless_only(env: PipelineEnv):
    print(f"\n=== AIMLESS-ONLY MODE: Searching under: {env.root_dir} ===\n")
    write_summary_header(env.summary_file)
    counts = new_counts()

    name = env.aimless_input_file.lower()
    if name.endswith(".hkl"):
        input_mode = "hkl"
    elif name.endswith(".mtz"):
        input_mode = "mtz"
    else:
        raise ValueError(
            f"AIMLESS_INPUT_FILE must be .hkl or .mtz, got '{env.aimless_input_file}'"
        )

    for ds in iter_datasets(env, env.aimless_input_file):
        print(f"\n--- CCP4-only dataset: {ds.dataset_id} ---")
        hklin_path = os.path.join(ds.processing_dir, env.aimless_input_file)

        result = run_ccp4_step(ds, env, counts, input_mode=input_mode, hklin_path=hklin_path)
        if result is None:
            continue
        finalize_dataset(ds, env, counts, *result)

    print(f"\nSummary written to: {env.summary_file}")
    print_counter(counts, env)


def dimple_only(env: PipelineEnv):
    if env.dimple_pdb is None:
        print("ERROR: DIMPLE_PDB must be set for dimple-only mode.")
        return

    print(f"\n=== DIMPLE-ONLY MODE: Searching under: {env.root_dir} ===\n")
    write_summary_header(env.summary_file)
    counts = new_counts()

    for ds in iter_datasets(env, "Final_with_FreeR.mtz"):
        print(f"\n--- DIMPLE-only dataset: {ds.dataset_id} ---")
        sg, res = parse_aimless_summary(os.path.join(ds.processing_dir, "aimless.log"))
        finalize_dataset(ds, env, counts, sg, res)

    print(f"\nSummary written to: {env.summary_file}")
    print_counter(counts, env)


# ============================================================
# MAIN
# ============================================================

MODES = {
    "full": full_pipeline,
    "aimless-only": aimless_only,
    "dimple-only": dimple_only,
}


def main():
    print("\n====================================================")
    print("  WARNING")
    print("  Do NOT move, rename, or delete files or folders")
    print("  under the raw or processed data roots")
    print("  while this script is running.")
    print("====================================================\n")

    runner = MODES.get(MODE)
    if runner is None:
        print(f"ERROR: Unknown MODE='{MODE}'. Use one of: {', '.join(MODES)}.")
        return
    runner(ENV)


if __name__ == "__main__":
    main()
